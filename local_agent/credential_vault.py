"""Local connector credential foundation; not a live OAuth or connector client.

Windows DPAPI CurrentUser is the only production provider. Unsupported systems
fail closed; no plaintext fallback. Public metadata never includes a secret or
full account identity. Callers must show the challenge to the local owner and
require an explicit approval action. _read_for_adapter is not an HTTP API.
"""
from __future__ import annotations

import base64
import ctypes
from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import threading
import time
import uuid

SCOPES = {
    "gmail": frozenset({"gmail.read", "gmail.draft"}),
    "calendar": frozenset({"calendar.read"}),
    "drive": frozenset({"drive.read"}),
    "github": frozenset({"github.read"}),
    "mcp": frozenset({"mcp.discover"}),
    "rest": frozenset({"rest.read"}),
    "whatsapp": frozenset({"whatsapp.read"}),
    "tinyfish": frozenset({"tinyfish.research"}),
}
MAX_GRANTS = 64
MAX_PENDING = 32
MAX_RECORDS_BYTES = 3 * 1024 * 1024
_APPROVAL_SECONDS = 120


class VaultError(RuntimeError):
    """Generic safe error messages, never include credentials."""


class _Unavailable:
    available = False

    def protect(self, _data):
        raise VaultError("Secure local credential storage is unavailable")

    unprotect = protect


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class WindowsDPAPI:
    """OS-backed encryption scoped to the current Windows user (not machine)."""
    available = os.name == "nt"

    def _apply(self, raw: bytes, decrypt: bool) -> bytes:
        if not self.available:
            raise VaultError("Secure local credential storage is unavailable")
        try:
            crypt = ctypes.WinDLL("crypt32", use_last_error=True)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.LocalFree.argtypes = [ctypes.c_void_p]
            kernel.LocalFree.restype = ctypes.c_void_p
            fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
            fn.argtypes = [ctypes.POINTER(_DataBlob), ctypes.c_void_p,
                           ctypes.POINTER(_DataBlob), ctypes.c_void_p,
                           ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DataBlob)]
            fn.restype = ctypes.c_int
            src_raw = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
            entropy_raw = b"PersonalAgentOS connector vault v1"
            entropy_storage = (ctypes.c_ubyte * len(entropy_raw)).from_buffer_copy(entropy_raw)
            src = _DataBlob(len(raw), src_raw)
            entropy = _DataBlob(len(entropy_raw), entropy_storage)
            out = _DataBlob()
            try:
                # CRYPTPROTECT_UI_FORBIDDEN; no CRYPTPROTECT_LOCAL_MACHINE.
                if not fn(ctypes.byref(src), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(out)):
                    raise VaultError("Secure local credential storage failed")
                return ctypes.string_at(out.pbData, out.cbData)
            finally:
                ctypes.memset(src_raw, 0, len(raw))
                if out.pbData:
                    ctypes.memset(out.pbData, 0, out.cbData)
                    kernel.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
        except (OSError, AttributeError, ctypes.ArgumentError):
            raise VaultError("Secure local credential storage failed") from None

    def protect(self, raw: bytes) -> bytes:
        return self._apply(raw, False)

    def unprotect(self, raw: bytes) -> bytes:
        return self._apply(raw, True)


def _plain(value, maximum):
    if not isinstance(value, str) or not value or len(value) > maximum or any(
            ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise VaultError("Invalid connector authorization input")
    return value


def _scope_set(connector, scopes):
    if not isinstance(connector, str) or connector not in SCOPES:
        raise VaultError("Unknown connector")
    if not isinstance(scopes, (tuple, list)) or not scopes or any(not isinstance(s, str) for s in scopes):
        raise VaultError("Choose explicit supported scopes")
    chosen = tuple(sorted(set(scopes)))
    if len(chosen) != len(scopes) or not set(chosen) <= SCOPES[connector]:
        raise VaultError("Choose explicit supported scopes")
    return chosen


def _reparse(st):
    return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _safe_entry(path, directory=False):
    st = path.lstat()
    if path.is_symlink() or _reparse(st):
        raise VaultError("Unsafe local vault path")
    if directory:
        if not stat.S_ISDIR(st.st_mode) or path.resolve() != path.absolute():
            raise VaultError("Unsafe local vault path")
    elif not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise VaultError("Unsafe local vault file")
    return st


class CredentialVault:
    """One local-agent process owns the vault; updates atomic and thread-safe."""

    def __init__(self, app_data: Path, *, _provider=None, _clock=time.monotonic):
        self._provider = _provider if _provider is not None else (WindowsDPAPI() if os.name == "nt" else _Unavailable())
        self._clock = _clock
        self._lock = threading.RLock()
        self._pending = {}
        self._root = Path(app_data).absolute()
        self._folder = self._root / "credential_vault"
        self._file = self._folder / "grants.json"

    def available(self):
        return bool(self._provider.available)

    def _ready(self):
        if not self.available():
            raise VaultError("Secure local credential storage is unavailable")
        try:
            _safe_entry(self._root, directory=True)
            self._folder.mkdir(mode=0o700, exist_ok=True)
            _safe_entry(self._folder, directory=True)
        except OSError:
            raise VaultError("Secure local credential storage is unavailable") from None

    @contextmanager
    def _write_guard(self):
        # One CLI/process may update at a time. Readers see the old or new
        # complete file. Crash residue fails closed until owner inspection.
        self._ready()
        lock_path = self._folder / ".write-lock"
        try:
            fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError:
            raise VaultError("Vault is busy or its write lock is unavailable") from None
        try:
            # An offline confirmed reset must not race a separate vault CLI
            # writer. The reset also refuses an already-held .write-lock.
            from .maintenance import _no_recovery, MaintenanceError
            meta = self._root / ".maintenance"
            if meta.exists():
                try:
                    _no_recovery(meta)
                except MaintenanceError:
                    raise VaultError("Workspace maintenance blocks credential changes") from None
            yield
        finally:
            os.close(fd)
            lock_path.unlink(missing_ok=True)

    def _load(self):
        self._ready()
        try:
            st = _safe_entry(self._file)
        except FileNotFoundError:
            return {}
        try:
            if st.st_size > MAX_RECORDS_BYTES:
                raise VaultError("Vault data is invalid")
            with self._file.open("rb") as handle:
                actual = os.fstat(handle.fileno())
                if (st.st_dev, st.st_ino) != (actual.st_dev, actual.st_ino) or not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1:
                    raise VaultError("Unsafe local vault file")
                data = handle.read(MAX_RECORDS_BYTES + 1)
            if len(data) > MAX_RECORDS_BYTES:
                raise VaultError("Vault data is invalid")
            record = json.loads(data)
            if not isinstance(record, dict) or len(record) > MAX_GRANTS:
                raise VaultError("Vault data is invalid")
            for gid,r in record.items():
                if not isinstance(gid, str) or len(gid) != 32 or any(c not in "0123456789abcdef" for c in gid) or not isinstance(r, dict):
                    raise VaultError("Vault data is invalid")
                if set(r) != {"connector", "scopes", "created_at", "ciphertext"}:
                    raise VaultError("Vault data is invalid")
                _scope_set(r["connector"], r["scopes"])
                if not isinstance(r["created_at"], int) or not isinstance(r["ciphertext"], str):
                    raise VaultError("Vault data is invalid")
            return record
        except (OSError, ValueError, TypeError, KeyError):
            raise VaultError("Vault data is invalid") from None

    def _save(self, records):
        data = json.dumps(records, separators=(",", ":"), sort_keys=True).encode()
        if len(data) > MAX_RECORDS_BYTES:
            raise VaultError("Vault capacity reached")
        self._ready()
        try:
            try:
                _safe_entry(self._file)
            except FileNotFoundError:
                pass
            fd, name = tempfile.mkstemp(prefix=".grant-", dir=self._folder)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(name, self._file)
            finally:
                Path(name).unlink(missing_ok=True)
        except OSError:
            raise VaultError("Secure local credential storage failed") from None

    @staticmethod
    def _public(gid, record):
        return {"grant_id": gid, "connector": record["connector"],
                "scopes": list(record["scopes"]), "created_at": record["created_at"],
                "status": "authorized_local"}

    def metadata(self):
        if not self.available():
            return {"available": False, "grants": []}
        with self._lock:
            return {"available": True, "grants": [self._public(gid, r) for gid,r in self._load().items()]}

    def _maintenance_epoch(self):
        from .maintenance import _journal, MaintenanceError
        meta = self._root / ".maintenance"
        if not meta.exists():
            return None
        try:
            journal = _journal(meta)
            if journal and journal["state"] == "in_progress":
                raise VaultError("Workspace maintenance blocks credential changes")
            return journal["id"] if journal else None
        except MaintenanceError:
            raise VaultError("Workspace maintenance blocks credential changes") from None

    def request_approval(self, connector, account, scopes):
        if not self.available():
            raise VaultError("Secure local credential storage is unavailable")
        account = _plain(account, 256)
        chosen = _scope_set(connector, scopes)
        with self._lock:
            now = self._clock()
            self._pending = {k:v for k,v in self._pending.items() if v[3] > now}
            if len(self._pending) >= MAX_PENDING:
                raise VaultError("Too many pending approvals")
            token = secrets.token_urlsafe(32)
            self._pending[token] = (connector, account, chosen, now + _APPROVAL_SECONDS, self._maintenance_epoch())
        return {"approval": token, "connector": connector, "scopes": list(chosen),
                "account_hint": account[0] + "***", "expires_in_seconds": _APPROVAL_SECONDS,
                "executed": False}

    def approve(self, approval, connector, account, scopes, credential):
        if not self.available():
            raise VaultError("Secure local credential storage is unavailable")
        approval = _plain(approval, 80)
        account = _plain(account, 256)
        chosen = _scope_set(connector, scopes)
        credential = _plain(credential, 16384)
        with self._lock:
            item = self._pending.get(approval)
            if not item or item[3] <= self._clock() or item[:3] != (connector, account, chosen):
                raise VaultError("Approval is invalid, expired or already used")
            self._pending.pop(approval)
            with self._write_guard():
                if item[4] != self._maintenance_epoch():
                    raise VaultError("Approval invalidated by workspace reset")
                records = self._load()
                if len(records) >= MAX_GRANTS:
                    raise VaultError("Vault capacity reached")
                gid = uuid.uuid4().hex
                # Bind metadata and ID inside DPAPI ciphertext to prevent privilege tampering.
                payload = json.dumps({"grant_id": gid, "connector": connector, "account": account,
                                      "scopes": chosen, "credential": credential}, separators=(",", ":")).encode()
                encrypted = self._provider.protect(payload)
                rec = {"connector": connector, "scopes": list(chosen), "created_at": int(time.time()),
                       "ciphertext": base64.b64encode(encrypted).decode("ascii")}
                records[gid] = rec
                self._save(records)
                return self._public(gid, rec)

    def revoke(self, grant_id):
        grant_id = _plain(grant_id, 32)
        with self._lock, self._write_guard():
            records = self._load()
            if grant_id not in records:
                return False
            del records[grant_id]
            self._save(records)
            return True

    def _read_for_adapter(self, grant_id, connector, account, scope):
        """Internal adapter access only, never a route or JSON serializer."""
        grant_id = _plain(grant_id, 32)
        account = _plain(account, 256)
        _scope_set(connector, [scope])
        with self._lock:
            record = self._load().get(grant_id)
            if not record or record["connector"] != connector or scope not in record["scopes"]:
                raise VaultError("Connector authorization is missing")
            try:
                raw = self._provider.unprotect(base64.b64decode(record["ciphertext"], validate=True))
                grant = json.loads(raw)
                if (grant["grant_id"] != grant_id or grant["connector"] != connector or
                        grant["scopes"] != record["scopes"] or scope not in grant["scopes"] or
                        not hmac.compare_digest(grant["account"].encode(), account.encode())):
                    raise VaultError("Connector authorization is missing")
                return _plain(grant["credential"], 16384)
            except (ValueError, KeyError, TypeError, AttributeError):
                raise VaultError("Connector authorization is invalid") from None
