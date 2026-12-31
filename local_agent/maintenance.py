"""Offline, owner-operated workspace export and disposable reset.

Only the official local_agent runner may share a registered root. No automatic
recovery, no arbitrary deletion, no database/key/vault/mail export. Reset
cannot undo any already dispatched external action.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
import time

from . import workspace_files

_TARGET_FILES = {"access.token", "memory.key", "agent.sqlite", "agent.sqlite-wal", "agent.sqlite-shm", "agent.sqlite-journal"}
_TARGET_DIRS = {"notes", "artifacts", "workspace", "mail_inbox", "credential_vault", "coding_workbenches"}
_META = ".maintenance"
_MAX_EXPORT = 4 * 1024 * 1024
_MAX_FILES = 500
_MAX_TREE = 5000
_ID = re.compile(r"[0-9a-f]{32}\Z")
_SECRET = re.compile(r"(?i)\b(?:password|passcode|secret|token|credentials?|api[ _-]?key|private key|seed phrase|otp|verification code|cvv|cvc|bank account|card number|bearer)\b|(?:gh[pousr]_|github_pat_|sk-|nvapi-)[A-Za-z0-9_-]{12,}|(?:\d[ -]?){9,}|BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY")


class MaintenanceError(RuntimeError):
    pass


def _plain(path, directory=False):
    st = path.lstat()
    if path.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400:
        raise MaintenanceError("Unsafe link or reparse point")
    if directory:
        if not stat.S_ISDIR(st.st_mode) or path.resolve() != path.absolute():
            raise MaintenanceError("Unsafe workspace directory")
    elif not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise MaintenanceError("Unsafe workspace file")
    return st


def _canonical(root):
    root = Path(root).absolute()
    if root.resolve() != root:
        raise MaintenanceError("Use the exact non-linked workspace directory")
    return root


def _atomic(path, value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    fd, name = tempfile.mkstemp(prefix=".maintenance-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.exists() or path.is_symlink():
            _plain(path)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _json(path):
    try:
        st = _plain(path)
        if st.st_size > 16384:
            raise MaintenanceError("Invalid maintenance record")
        with path.open("rb") as f:
            value = json.loads(f.read(16385))
        if not isinstance(value, dict):
            raise MaintenanceError("Invalid maintenance record")
        return value
    except (OSError, ValueError):
        raise MaintenanceError("Invalid maintenance record") from None


def _exists(path):
    return path.exists() or path.is_symlink()


def _marker(root, *, create=False, disposable=False):
    root = _canonical(root)
    if create:
        root.mkdir(mode=0o700, parents=False, exist_ok=True)
    try:
        _plain(root, True)
    except OSError:
        raise MaintenanceError("Workspace does not exist") from None
    meta = root / _META
    if create:
        meta.mkdir(mode=0o700, exist_ok=True)
    try:
        _plain(meta, True)
    except OSError:
        raise MaintenanceError("Managed workspace required") from None
    marker = meta / "root.json"
    if create and not _exists(marker):
        # Concurrent official runners must agree on one identity; O_EXCL.
        value = {"id": secrets.token_hex(16), "path": str(root), "disposable": disposable}
        try:
            fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(json.dumps(value).encode()); f.flush(); os.fsync(f.fileno())
        except FileExistsError:
            pass
    data = _json(marker)
    if set(data) != {"id", "path", "disposable"} or not isinstance(data["id"], str) or not _ID.fullmatch(data["id"]) or data["path"] != str(root) or type(data["disposable"]) is not bool:
        raise MaintenanceError("Workspace identity mismatch")
    return root, meta, data


@contextlib.contextmanager
def _lock(meta):
    # A real OS advisory lock is automatically released after process death.
    # The fixed lock inode survives and is never deleted, avoiding split locks.
    path = meta / "exclusive.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_BINARY",0)
    try:
        before = _plain(path) if _exists(path) else None
        fd = os.open(path, flags, 0o600)
    except OSError:
        raise MaintenanceError("Workspace lock unavailable") from None
    try:
        current = os.fstat(fd)
        if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1 or (before and (before.st_dev,before.st_ino)!=(current.st_dev,current.st_ino)):
            raise MaintenanceError("Unsafe workspace lock")
        if current.st_size == 0:
            os.write(fd,b"\0")
            os.fsync(fd)
        os.lseek(fd,0,os.SEEK_SET)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise MaintenanceError("Workspace busy; stop its local service before maintenance") from None
        yield
    finally:
        os.close(fd)


def _journal(meta):
    p = meta / "reset.json"
    if not _exists(p):
        return None
    value = _json(p)
    if not isinstance(value.get("id"), str) or not _ID.fullmatch(value["id"]) or value.get("state") not in ("in_progress", "complete") or not isinstance(value.get("root_id"), str) or not _ID.fullmatch(value["root_id"]):
        raise MaintenanceError("Invalid maintenance journal")
    return value


def _no_recovery(meta):
    j = _journal(meta)
    if j and j["state"] == "in_progress":
        raise MaintenanceError("Reset interrupted; explicit maintenance recovery required")


def initialize_disposable(root):
    root = _canonical(root)
    # Never convert an existing/nonempty user-data directory to disposable.
    if root.exists():
        _plain(root, True)
        if any(root.iterdir()):
            raise MaintenanceError("Disposable workspace must be new or empty")
    _, _, data = _marker(root, create=True, disposable=True)
    if not data["disposable"]:
        raise MaintenanceError("Root already registered as ordinary")
    return {"root_id": data["id"], "disposable": True}


@contextlib.contextmanager
def runtime_guard(root):
    root, meta, _ = _marker(root, create=True)
    with _lock(meta):
        _no_recovery(meta)
        yield root


@contextlib.contextmanager
def offline_guard(root):
    root, meta, marker = _marker(root)
    with _lock(meta):
        _no_recovery(meta)
        yield root, meta, marker


def _table_names(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _db_read(root):
    db = root / "agent.sqlite"
    _plain(db)
    return sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=1)


def export_workspace(root, destination):
    """Export verified registered text workspace files only, no credentials."""
    destination = Path(destination).absolute()
    if destination.resolve() != destination or _exists(destination):
        raise MaintenanceError("Choose a fresh non-linked export file")
    _plain(destination.parent, True)
    with offline_guard(root) as (root, _, marker):
        if root in destination.parents or destination == root:
            raise MaintenanceError("Export destination must be outside the workspace")
        db = _db_read(root)
        try:
            if "workspace_files" not in _table_names(db):
                rows = []
            else:
                rows = db.execute("SELECT path,size,digest FROM workspace_files ORDER BY path LIMIT ?", (_MAX_FILES + 1,)).fetchall()
        finally:
            db.close()
        if len(rows) > _MAX_FILES:
            raise MaintenanceError("Workspace export exceeds the file limit")
        contents = []
        omitted = 0
        for path, size, digest in rows:
            # Paths, content and digest are verified by the same scoped workspace reader.
            if _SECRET.search(path):
                omitted += 1
                continue
            text = workspace_files.read_file(root / "workspace", path, size, digest)
            if _SECRET.search(text):
                omitted += 1
                continue
            contents.append({"path":path, "text":text, "sha256":digest})
        out = {"format":"personal-agent-text-workspace-export/v1", "root_id":marker["id"],
               "files":contents, "omitted_sensitive":omitted,
               "excludes":["credential vault","tokens and encryption keys","database","mail inbox","notes","artifacts"],
               "restore":"manual review only; no automatic restore or tool execution"}
        raw = json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode()
        if len(raw) > _MAX_EXPORT:
            raise MaintenanceError("Workspace export exceeds the byte limit")
        fd, name = tempfile.mkstemp(prefix=".workspace-export-", dir=destination.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw); f.flush(); os.fsync(f.fileno())
            os.link(name,destination)  # Atomic publication, never overwrite.
        finally:
            Path(name).unlink(missing_ok=True)
        return {"files":len(contents), "omitted_sensitive":omitted, "sha256":hashlib.sha256(raw).hexdigest()}


def _require_disposable(marker):
    if not marker["disposable"]:
        raise MaintenanceError("Ordinary or user-data reset is not enabled; use a separately initialized disposable workspace")


def _scan(path, budget):
    budget[0] += 1
    if budget[0] > _MAX_TREE:
        raise MaintenanceError("Reset tree exceeds safety limit")
    st = path.lstat()
    if stat.S_ISDIR(st.st_mode):
        _plain(path, True)
        for child in path.iterdir():
            _scan(child, budget)
    else:
        _plain(path)


def _preflight(root):
    known = _TARGET_FILES | _TARGET_DIRS | {_META}
    if any(child.name not in known for child in root.iterdir()):
        raise MaintenanceError("Unrecognized workspace entries; reset refused")
    if _exists(root/"credential_vault"/".write-lock"):
        raise MaintenanceError("A vault write may be active; reset refused")
    budget = [0]
    for name in sorted(_TARGET_FILES | _TARGET_DIRS):
        item = root/name
        if _exists(item):
            _plain(item, name in _TARGET_DIRS)
            if name in _TARGET_DIRS:
                _scan(item, budget)


def preview_reset(root, *, clock=time.time):
    with offline_guard(root) as (root, meta, marker):
        _require_disposable(marker)
        _preflight(root)
        from .backup import _receipt
        backup = _receipt(root, meta, marker)
        token = secrets.token_urlsafe(32)
        challenge = {"root_id":marker["id"], "digest":hashlib.sha256(token.encode()).hexdigest(),
                     "backup_sha256":backup["sha256"], "expires":clock()+300}
        _atomic(meta/"challenge.json", challenge)
        return {"root_id":marker["id"], "challenge":token, "expires_in_seconds":300,
                "target":str(root), "backup_sha256":backup["sha256"], "delete_only":sorted(_TARGET_FILES | _TARGET_DIRS),
                "notice":"Deletes this disposable workspace, revokes local grants, cannot undo dispatched actions."}


def _pause_and_revoke(root):
    db = root/"agent.sqlite"
    if not _exists(db):
        return
    _plain(db)
    with contextlib.closing(sqlite3.connect(db, timeout=1)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        tables = _table_names(conn)
        # Later local specialist workers may persist leases independently of
        # ordinary tasks. Never wipe an uncertain in-flight record.
        for table in ("specialist_jobs", "specialist_runs", "autonomous_runs", "autonomous_steps", "public_research_checks"):
            if table not in tables:
                continue
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            fields = [field for field in ("status", "state") if field in columns]
            if not fields:
                if table=="specialist_jobs" and {"enabled","next_due"} <= columns:
                    continue  # Known schedule rows; runs own the lease state.
                if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise MaintenanceError("Unknown specialist lease state; reset refused")
                continue
            for field in fields:
                query = f"SELECT 1 FROM {table} WHERE lower({field}) IN ('running','leased','claimed','executing','dispatching','in_progress','active') LIMIT 1"
                if conn.execute(query).fetchone():
                    raise MaintenanceError("In-flight worker lease; reset refused pending manual investigation")
        if "settings" in tables:
            conn.execute("UPDATE settings SET value=1 WHERE key='stopped'")
        if "tasks" in tables:
            conn.execute("UPDATE tasks SET status='cancelled' WHERE status IN ('pending','scheduled','approved','awaiting_approval','workflow_waiting')")
            if conn.execute("SELECT 1 FROM tasks WHERE status='running' LIMIT 1").fetchone():
                raise MaintenanceError("In-flight action record; reset refused pending manual investigation")
        for table in ("schedules", "goals", "specialist_jobs"):
            if table in tables:
                conn.execute(f"UPDATE {table} SET enabled=0")
        if "public_research_watches" in tables:
            conn.execute("UPDATE public_research_watches SET state='disabled',next_due=NULL,claim_id=NULL")
        for device_table in ("paired_devices","phone_devices"):
            if device_table in tables:
                conn.execute(f"UPDATE {device_table} SET revoked=1")
        for table in ("pairing_offers","device_challenges","phone_offers","phone_challenges"):
            if table in tables: conn.execute(f"DELETE FROM {table}")

def _remove(path):
    if not _exists(path):
        return
    st = path.lstat()
    if stat.S_ISDIR(st.st_mode):
        _plain(path, True)
        for child in path.iterdir():
            _remove(child)
        path.rmdir()
    else:
        _plain(path)
        path.unlink()


def _finish_reset(root, meta, journal):
    _preflight(root)
    _pause_and_revoke(root)
    # Remove scoped contents only; reset journal and root identity survive.
    for name in sorted(_TARGET_DIRS):
        _remove(root/name)
    for name in sorted(_TARGET_FILES):
        _remove(root/name)
    from .engine import Engine
    fresh = Engine(root)
    fresh.set_stop(True)
    receipt = {**journal, "state":"complete", "completed_at":int(time.time()),
               "stopped":True, "local_grants_removed":True}
    _atomic(meta/"reset.json", receipt)
    return receipt


def confirm_reset(root, root_id, token, *, clock=time.time):
    with offline_guard(root) as (root, meta, marker):
        _require_disposable(marker)
        if root_id != marker["id"] or not isinstance(token,str) or len(token)>80 or not token.isascii():
            raise MaintenanceError("Reset approval is invalid")
        challenge = _json(meta/"challenge.json")
        if challenge.get("root_id") != root_id or not isinstance(challenge.get("expires"), (int,float)) or challenge["expires"] <= clock() or not isinstance(challenge.get("digest"), str) or not hmac.compare_digest(challenge["digest"],hashlib.sha256(token.encode()).hexdigest()):
            raise MaintenanceError("Reset approval is invalid, expired or already used")
        _preflight(root)
        from .backup import _receipt
        if not isinstance(challenge.get("backup_sha256"),str):
            raise MaintenanceError("Fresh verified encrypted backup required")
        backup=_receipt(root,meta,marker,expected=challenge["backup_sha256"])
        # Persist STOP/revocation and refuse recorded in-flight work before any wipe.
        _pause_and_revoke(root)
        # Journal first, so partially completed destructive work always blocks startup.
        journal = {"id":secrets.token_hex(16), "state":"in_progress", "root_id":root_id, "backup_sha256":backup["sha256"],"operation":"reset"}
        _atomic(meta/"reset.json", journal)
        (meta/"challenge.json").unlink()
        return _finish_reset(root,meta,journal)


def recover_reset(root, root_id, reset_id):
    root, meta, marker = _marker(root)
    _require_disposable(marker)
    with _lock(meta):
        journal = _journal(meta)
        if not journal or journal["state"] != "in_progress" or journal["root_id"] != root_id or marker["id"] != root_id or journal["id"] != reset_id:
            raise MaintenanceError("No matching interrupted approved reset")
        # A newly authorized full reset remains recoverable only while the
        # exact verified backup still exists. An interrupted fresh-root restore
        # may be discarded; that root contained no previous owner data.
        if journal.get("operation") != "restore":
            from .backup import _receipt
            if not isinstance(journal.get("backup_sha256"),str):
                raise MaintenanceError("Previous-version journal lacks verified backup; manual recovery required")
            _receipt(root,meta,marker,fresh=False,expected=journal["backup_sha256"])
        challenge=meta/"challenge.json"
        if _exists(challenge):
            _plain(challenge); challenge.unlink()
        return _finish_reset(root,meta,journal)


def recovery_status(root):
    root, meta, marker = _marker(root)
    try:
        with _lock(meta): busy=False
    except MaintenanceError:
        busy=True
    return {"root_id":marker["id"], "disposable":marker["disposable"], "journal":_journal(meta),
            "busy":busy}


def main(argv=None):
    parser=argparse.ArgumentParser(description="Offline Personal Agent maintenance (no live user-data reset)")
    parser.add_argument("--data-dir", required=True, type=Path)
    sub=parser.add_subparsers(dest="command", required=True)
    for command in ("init-disposable","preview-reset","confirm-reset","recovery-status","recover-reset"):
        sub.add_parser(command)
    export=sub.add_parser("export-workspace")
    export.add_argument("destination", type=Path)
    args=parser.parse_args(argv)
    try:
        if args.command=="init-disposable": value=initialize_disposable(args.data_dir)
        elif args.command=="export-workspace": value=export_workspace(args.data_dir,args.destination)
        elif args.command=="preview-reset": value=preview_reset(args.data_dir)
        elif args.command=="recovery-status": value=recovery_status(args.data_dir)
        else:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise MaintenanceError("Interactive owner terminal required")
            root_id=input("Exact workspace ID: ").strip()
            token=input("Challenge or recovery ID: ").strip()
            if input("Type DELETE DISPOSABLE WORKSPACE: ")!="DELETE DISPOSABLE WORKSPACE":
                raise MaintenanceError("Reset cancelled")
            if args.command=="confirm-reset": value=confirm_reset(args.data_dir,root_id,token)
            else: value=recover_reset(args.data_dir,root_id,token)
        print(json.dumps(value,ensure_ascii=True))
        return 0
    except (MaintenanceError,OSError,sqlite3.Error,RuntimeError,ValueError,EOFError,KeyboardInterrupt):
        print("Maintenance refused, incomplete or unavailable. Review workspace status; no external action is reversible.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
