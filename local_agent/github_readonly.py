"""Narrow GitHub repository metadata adapter; no general HTTP or write methods.

Caller must explicitly approve an individual GitHub grant for the exact
owner/repo resource plus github.read scope, using a user-provisioned credential.
No access to GCM, environment credentials, other repos or unrelated accounts.
This module performs a request only when invoked by a trusted local adapter;
it is not registered as a tool, an HTTP route, or an autonomous task.
"""
from __future__ import annotations

import json
import re
import time

import httpx

from .credential_vault import CredentialVault, VaultError


class GitHubReadError(RuntimeError):
    """Safe generic error; do not forward provider exception bodies."""


_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?\Z")
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
_MAX_BODY = 128 * 1024


def repository_target(owner, repo):
    if not isinstance(owner, str) or not isinstance(repo, str) or not _OWNER.fullmatch(owner) or not _REPO.fullmatch(repo) or repo in (".", ".."):
        raise GitHubReadError("Use an exact GitHub owner and repository name")
    return owner.lower() + "/" + repo.lower()


class GitHubRepositoryReader:
    def __init__(self, vault: CredentialVault, *, _transport=None):
        self._vault = vault
        self._transport = _transport

    def read_metadata(self, grant_id: str, owner: str, repo: str, *, should_abort=None):
        target = repository_target(owner, repo)
        if should_abort is not None and should_abort():
            raise GitHubReadError("Read cancelled before credential access")
        token = self._vault._read_for_adapter(grant_id, "github", target, "github.read")
        if not token.isascii() or not re.fullmatch(r"[A-Za-z0-9_\-.]{1,1024}", token):
            raise GitHubReadError("GitHub credential format is unsupported")
        return self._read(target, token, should_abort)

    def read_public_metadata(self, owner: str, repo: str, *, should_abort=None):
        """Public metadata only; no credential lookup or Authorization header."""
        return self._read(repository_target(owner, repo), None, should_abort)

    def read_public_work(self, owner: str, repo: str, operation: str, *, should_abort=None):
        """Read bounded issue or pull request summaries from an exact public repository.
        This is never executed with a credential, never fetches comments/body links,
        never follows redirects, and cannot submit, edit or write.
        """
        target=repository_target(owner,repo)
        if operation not in ("issues","pulls"):
            raise GitHubReadError("Unsupported public work operation")
        url="https://api.github.com/repos/"+target+"/"+operation+"?state=all&per_page=5&sort=updated&direction=desc"
        headers={"Accept":"application/vnd.github+json","Accept-Encoding":"identity",
                 "X-GitHub-Api-Version":"2022-11-28","User-Agent":"Personal-Agent-OS-ReadOnly"}
        try:
            deadline=time.monotonic()+15;raw=bytearray()
            with httpx.Client(timeout=httpx.Timeout(8,connect=4),follow_redirects=False,trust_env=False,transport=self._transport) as client:
                if should_abort and should_abort():raise GitHubReadError("Read cancelled")
                with client.stream("GET",url,headers=headers) as res:
                    if res.status_code!=200 or res.headers.get("Content-Encoding","identity").lower()!="identity":
                        raise GitHubReadError("Public work read failed or was not authorized")
                    for chunk in res.iter_bytes():
                        if should_abort and should_abort():raise GitHubReadError("Read cancelled")
                        if time.monotonic()>deadline or len(raw)+len(chunk)>512*1024:raise GitHubReadError("Public work response exceeded limit")
                        raw.extend(chunk)
            if should_abort and should_abort():raise GitHubReadError("Read cancelled")
            data=json.loads(raw)
            if not isinstance(data,list) or len(data)>5:raise GitHubReadError("Unexpected public work response")
            results=[]
            for row in data:
                if not isinstance(row,dict):raise GitHubReadError("Unexpected work record")
                if operation=="issues" and "pull_request" in row:continue # GitHub issue endpoint includes PRs
                number=row.get("number");title=row.get("title");state=row.get("state")
                if type(number) is not int or not 1<=number<=2147483647 or not isinstance(title,str) or state not in ("open","closed"):
                    raise GitHubReadError("Invalid work summary")
                expected="https://github.com/"+target+("/pull/" if operation=="pulls" else "/issues/")+str(number)
                if not isinstance(row.get("html_url"),str) or row["html_url"].lower()!=expected.lower():
                    raise GitHubReadError("Unexpected repository or link")
                title="".join(ch if ch.isprintable() and not 0xD800<=ord(ch)<=0xDFFF else " " for ch in title)[:256]
                updated=row.get("updated_at")
                if not isinstance(updated,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",updated):
                    updated=None
                results.append({"number":number,"title":title,"state":state,"updated_at":updated,"url":expected})
            return {"repository":target,"operation":operation,"items":results,"source":url,"read_only":True,
                    "authorization":"public_no_credential","untrusted_content":True,
                    "limit":5,"note":"First five provider records only. Issue records exclude pull requests. No body, comments, account data or write operation."}
        except (httpx.HTTPError,UnicodeError,ValueError):
            raise GitHubReadError("GitHub public work read failed or returned invalid metadata") from None

    def _read(self, target, token, should_abort):
        url = "https://api.github.com/repos/" + target
        headers = {
            "Accept": "application/vnd.github+json",
            "Accept-Encoding": "identity",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Personal-Agent-OS-ReadOnly",
        }
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        try:
            deadline = time.monotonic() + 15
            with httpx.Client(timeout=httpx.Timeout(8.0, connect=4.0), follow_redirects=False,
                              trust_env=False, transport=self._transport) as client:
                if should_abort is not None and should_abort():
                    raise GitHubReadError("Read cancelled before dispatch")
                with client.stream("GET", url, headers=headers) as res:
                    if res.status_code != 200:
                        raise GitHubReadError("GitHub repository read failed or was not authorized")
                    if res.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise GitHubReadError("GitHub response encoding is unsupported")
                    raw = bytearray()
                    for chunk in res.iter_bytes():
                        if should_abort is not None and should_abort():
                            raise GitHubReadError("Read cancelled; response discarded")
                        if time.monotonic() > deadline or len(raw) + len(chunk) > _MAX_BODY:
                            raise GitHubReadError("GitHub response exceeded the safe limit")
                        raw.extend(chunk)
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("full_name"), str) or data["full_name"].lower() != target:
                raise GitHubReadError("GitHub returned an unexpected repository")
            if not isinstance(data.get("private"), bool) or not isinstance(data.get("archived"), bool):
                raise GitHubReadError("GitHub returned invalid metadata")
            if token is None and data["private"]:
                raise GitHubReadError("Public read cannot return private repository metadata")
            default_branch = data.get("default_branch")
            if not isinstance(default_branch, str) or not default_branch or len(default_branch) > 200 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in default_branch):
                raise GitHubReadError("GitHub returned invalid metadata")
            return {"repository": target, "private": data["private"], "archived": data["archived"],
                    "default_branch": default_branch, "source": url, "read_only": True,
                    "authorization": "vault_grant" if token is not None else "public_no_credential",
                    "untrusted_content": True}
        except (httpx.HTTPError, UnicodeError, ValueError):
            raise GitHubReadError("GitHub repository read failed or returned invalid metadata") from None
