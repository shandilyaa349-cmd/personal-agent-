"""Fixed Google Workspace account metadata reads, never arbitrary URLs or mutations."""
from __future__ import annotations
import hmac
import json
import re
import time
import httpx

OPERATIONS = {
    "gmail": ("gmail.read", "https://gmail.googleapis.com/gmail/v1/users/me/profile",
              "emailAddress", "https://www.googleapis.com/auth/gmail.metadata"),
    "calendar": ("calendar.read", "https://www.googleapis.com/calendar/v3/users/me/calendarList/primary",
                 "id,primary", "https://www.googleapis.com/auth/calendar.calendarlist.readonly"),
    "drive": ("drive.read", "https://www.googleapis.com/drive/v3/about",
              "user(emailAddress)", "https://www.googleapis.com/auth/drive.metadata.readonly"),
}

class GoogleMetadataError(RuntimeError):
    pass

def account_identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_~-]{1,64}@[A-Za-z0-9.-]{1,190}", value):
        raise GoogleMetadataError("Invalid exact account")
    return value

class GoogleMetadataReader:
    def __init__(self, vault, *, _transport=None):
        self.vault = vault
        self._transport = _transport

    def read(self, provider, grant_id, account, *, should_abort):
        account_identifier(account)
        if provider not in OPERATIONS or should_abort():
            raise GoogleMetadataError("Unsupported or cancelled read")
        scope, endpoint, fields, _ = OPERATIONS[provider]
        secret = self.vault._read_for_adapter(grant_id, provider, account, scope)
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,4096}=*", secret) or len(secret) > 4096:
            raise GoogleMetadataError("Unsupported credential")
        deadline = time.monotonic() + 15
        try:
            with httpx.Client(timeout=httpx.Timeout(8, connect=4), follow_redirects=False,
                              trust_env=False, transport=self._transport) as client:
                if should_abort():
                    raise GoogleMetadataError("Cancelled")
                with client.stream("GET", endpoint, params={"fields": fields},
                                   headers={"Authorization": "Bearer " + secret,
                                            "Accept": "application/json", "Accept-Encoding": "identity"}) as response:
                    if response.status_code != 200:
                        raise GoogleMetadataError("Provider access denied or unavailable")
                    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise GoogleMetadataError("Unsupported response encoding")
                    if response.headers.get("Content-Type", "").split(";", 1)[0].lower() != "application/json":
                        raise GoogleMetadataError("Unsupported response type")
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if should_abort() or time.monotonic() > deadline or len(raw) + len(chunk) > 16384:
                            raise GoogleMetadataError("Cancelled or response limit exceeded")
                        raw.extend(chunk)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise GoogleMetadataError("Invalid response")
            if provider == "gmail":
                observed = data.get("emailAddress")
            elif provider == "calendar":
                observed = data.get("id") if data.get("primary") is True else None
            else:
                user = data.get("user")
                observed = user.get("emailAddress") if isinstance(user, dict) else None
            if not isinstance(observed, str) or not hmac.compare_digest(observed.encode("utf-8"), account.encode("utf-8")):
                raise GoogleMetadataError("Remote account does not match exact grant")
            if should_abort() or not hmac.compare_digest(
                    self.vault._read_for_adapter(grant_id, provider, account, scope), secret):
                raise GoogleMetadataError("Read revoked or cancelled")
            return {"provider": provider, "operation": "account_metadata",
                    "account_matched": True, "read_only": True, "source": endpoint,
                    "network_used": True, "status": "fetched", "credential_exposed": False}
        except (httpx.HTTPError, ValueError, UnicodeError, TypeError):
            raise GoogleMetadataError("Provider metadata unavailable or invalid") from None
