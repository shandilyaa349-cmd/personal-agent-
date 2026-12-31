"""Owner-only API for a deliberately narrow credential-backed connector.

Provision credentials with vault_cli in an interactive local terminal. No
credential is accepted by an HTTP route or given to a model. Every read
requires a fresh one-time approval bound to the exact grant and repository.
"""
from __future__ import annotations

import secrets
import threading
import time
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .credential_vault import CredentialVault, VaultError
from .github_readonly import GitHubRepositoryReader, GitHubReadError, repository_target
from .google_metadata import GoogleMetadataReader, GoogleMetadataError, OPERATIONS, account_identifier
from .google_resource import GoogleResourceReader, RESOURCE, resource_target
from .rest_local import RestScope, RestApproved, LocalRestError, bound_scope, read as read_local_rest


class RepoScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grant_id: str = Field(pattern=r"^(?:public|[0-9a-f]{32})$")
    owner: str = Field(min_length=1, max_length=39)
    repo: str = Field(min_length=1, max_length=100)
    operation: Literal["metadata","issues","pulls","readme","audit"] = "metadata"


class ApprovedRead(RepoScope):
    approval_token: str = Field(min_length=32, max_length=80)


class GoogleScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["gmail", "calendar", "drive"]
    grant_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    account: str = Field(min_length=3, max_length=256)


class GoogleApprovedRead(GoogleScope):
    approval_token: str = Field(min_length=32, max_length=80)


class GoogleResourceScope(GoogleScope):
    resource_id: str = Field(min_length=1,max_length=200)


class GoogleResourceApproved(GoogleResourceScope):
    approval_token: str = Field(min_length=32,max_length=80)


class MastodonScope(BaseModel):
    model_config=ConfigDict(extra="forbid")
    account: str = Field(min_length=1,max_length=30)

class MastodonApproved(MastodonScope):
    approval_token: str = Field(min_length=32,max_length=80)

class ConnectorAccess:
    """Local owner authorization and STOP latch, independent of the model."""

    def __init__(self, engine, *, vault=None, reader=None, google_reader=None, google_resource_reader=None, clock=time.monotonic):
        self.engine = engine
        self.vault = vault if vault is not None else CredentialVault(engine.root)
        self.reader = reader if reader is not None else GitHubRepositoryReader(self.vault)
        self.google_reader = google_reader if google_reader is not None else GoogleMetadataReader(self.vault)
        self.google_resource_reader = google_resource_reader if google_resource_reader is not None else GoogleResourceReader(self.vault)
        self.clock = clock
        self.lock = threading.RLock()
        self.pending = {}
        self.generation = 0
        self.router = APIRouter()
        self.router.add_api_route("/api/connectors/health", self.health, methods=["GET"])
        self.router.add_api_route("/api/connectors/rest/preview", self.rest_preview, methods=["POST"])
        self.router.add_api_route("/api/connectors/rest/read", self.rest_read, methods=["POST"])
        self.router.add_api_route("/api/connectors/vault", self.metadata, methods=["GET"])
        self.router.add_api_route("/api/connectors/google/capabilities", self.google_capabilities, methods=["GET"])
        self.router.add_api_route("/api/connectors/google/preview", self.google_preview, methods=["POST"])
        self.router.add_api_route("/api/connectors/google/read", self.google_read, methods=["POST"])
        self.router.add_api_route("/api/connectors/google/resources/health", self.google_resource_health, methods=["GET"])
        self.router.add_api_route("/api/connectors/google/resources/preview", self.google_resource_preview, methods=["POST"])
        self.router.add_api_route("/api/connectors/google/resources/read", self.google_resource_read, methods=["POST"])
        self.router.add_api_route("/api/connectors/mastodon/preview", self.mastodon_preview, methods=["POST"])
        self.router.add_api_route("/api/connectors/mastodon/read", self.mastodon_read, methods=["POST"])
        self.router.add_api_route("/api/connectors/github/preview", self.preview, methods=["POST"])
        self.router.add_api_route("/api/connectors/github/read", self.read, methods=["POST"])
        self.router.add_api_route("/api/connectors/vault/{grant_id}/revoke", self.revoke, methods=["POST"])

    def _running(self):
        if self.engine.stopped():
            raise HTTPException(409, "Emergency STOP active")

    def invalidate(self):
        with self.lock:
            self.generation += 1
            self.pending.clear()

    def metadata(self):
        try:
            return {**self.vault.metadata(), "provisioning": "interactive_local_cli_only",
                    "network_used": False, "account_verification": "not_established_by_local_grant"}
        except VaultError:
            raise HTTPException(503, "Local credential vault unavailable") from None

    def health(self):
        """Local configuration only, never remote account authentication."""
        try:
            grants = self.vault.metadata()["grants"]
            vault_status = "local_metadata_available"
        except VaultError:
            grants = []
            vault_status = "unavailable"
        providers = [{"id": "github", "adapter": "fixed_https_read_only", "local_grants": sum(
            g["connector"] == "github" and g["scopes"] == ["github.read"] for g in grants),
            "operations": ["public_metadata", "public_issues", "public_pulls", "public_readme", "public_audit", "authorized_metadata"]}]
        for provider, values in OPERATIONS.items():
            providers.append({"id": provider, "adapter": "fixed_https_read_only", "local_grants": sum(
                g["connector"] == provider and g["scopes"] == [values[0]] for g in grants),
                "operations": ["authorized_account_metadata", "authorized_exact_resource_metadata"]})
        providers.append({"id": "mastodon", "adapter": "fixed_public_profile", "local_grants": 0,
                          "operations": ["public_account_metadata"]})
        providers.append({"id":"rest","adapter":"pinned_loopback_tls_schema","local_grants":sum(g["connector"]=="rest" and g["scopes"]==["rest.read"] for g in grants),"operations":["authorized_exact_json_read"]})
        for provider in providers:
            provider["remote_health"] = "not_checked"
            provider["account_verified"] = False
            provider["write_operations"] = False
            provider["approval"] = "exact_single_use"
        return {"vault_status": vault_status, "providers": providers, "network_used": False,
                "credentials_exposed": False, "emergency_stop": self.engine.stopped()}

    def rest_preview(self, req: RestScope):
        try:scope=bound_scope(req)
        except LocalRestError:raise HTTPException(400,"Invalid exact local REST scope") from None
        with self.lock:
            self._running()
            grants=self.metadata()["grants"]
            if not any(g["grant_id"]==scope[0] and g["connector"]=="rest" and "rest.read" in g["scopes"] for g in grants):
                raise HTTPException(403,"Exact local REST grant required")
            # Scope verification at preview never decrypts or sends a credential.
            now=self.clock();self.pending={k:v for k,v in self.pending.items() if v[1]>now}
            if len(self.pending)>=32:raise HTTPException(429,"Too many pending approvals")
            token=secrets.token_urlsafe(32);self.pending[token]=(("rest_local",scope),now+90,self.generation)
        return {"grant_id":scope[0],"destination":f"https://127.0.0.1:{scope[1]}{scope[2]}","certificate_sha256":scope[3],"auth_header":scope[4],"fields":dict(scope[5]),"operation":"GET exact structured JSON","approval_token":token,"expires_seconds":90,"network_used":False,"authorization_note":"DPAPI grant must bind the exact URL, TLS certificate SHA-256 and header style. No credentials or action during review."}

    def rest_read(self, req: RestApproved):
        try:scope=bound_scope(req)
        except LocalRestError:raise HTTPException(400,"Invalid exact local REST scope") from None
        with self.lock:
            self._running();value=self.pending.pop(req.approval_token,None)
            if value is None or value[0]!=("rest_local",scope) or value[1]<=self.clock() or value[2]!=self.generation:
                raise HTTPException(403,"Missing, expired or mismatched approval")
            generation=self.generation
        def aborted():
            with self.lock:return self.generation!=generation or self.engine.stopped()
        try:result=read_local_rest(self.vault,scope,aborted)
        except VaultError:raise HTTPException(403,"Exact local REST grant unavailable") from None
        except LocalRestError:
            if aborted():raise HTTPException(409,"STOP or revocation observed; response discarded") from None
            raise HTTPException(502,"Pinned local REST response unavailable or invalid") from None
        if aborted():raise HTTPException(409,"STOP or revocation observed; response discarded")
        return result

    @staticmethod
    def _scope(req):
        try:
            return (req.grant_id, repository_target(req.owner, req.repo), req.operation)
        except GitHubReadError:
            raise HTTPException(400, "Invalid exact repository") from None

    def preview(self, req: RepoScope):
        scope = self._scope(req)
        with self.lock:
            self._running()
            if scope[2]!="metadata" and scope[0]!="public":
                raise HTTPException(403,"Issue/PR/README/audit summaries require public no-credential access")
            if scope[0] != "public":
                grants = self.metadata()["grants"]
                if not any(r["grant_id"] == scope[0] and r["connector"] == "github"
                           and "github.read" in r["scopes"] for r in grants):
                    raise HTTPException(403, "Exact GitHub read grant required")
            now = self.clock()
            self.pending = {k: v for k, v in self.pending.items() if v[1] > now}
            if len(self.pending) >= 32:
                raise HTTPException(429, "Too many pending approvals")
            token = secrets.token_urlsafe(32)
            self.pending[token] = (scope, now + 90, self.generation)
        return {"repository":scope[1],"grant_id":scope[0],"operation":"GET repository "+scope[2],
                "operation_scope":scope[2],"destination":"https://api.github.com/repos/"+scope[1]+("" if scope[2]=="metadata" else "/readme" if scope[2]=="readme" else " (default branch, root tree, web/local_agent first-level trees, allowlisted manifests)" if scope[2]=="audit" else "/"+scope[2]+"?state=all&per_page=5&sort=updated&direction=desc"),
                "approved_read_scope": ["public repository metadata", "default branch commit/tree identity", "root and exact web/local_agent first-level trees", "regular package.json, pyproject.toml, requirements.txt, Cargo.toml in those directories (max 8 manifests, 32 KiB each)"] if scope[2]=="audit" else [],
                "approval_token": token, "expires_seconds": 90, "network_used": False,
                "authorization_note": "Public repository exact read; no credential will be sent." if scope[0]=="public" else "Exact account and credential are verified at execution; no write or sending."}

    def read(self, req: ApprovedRead):
        scope = self._scope(req)
        with self.lock:
            self._running()
            value = self.pending.pop(req.approval_token, None)
            if value is None or value[0] != scope or value[1] <= self.clock() or value[2] != self.generation:
                raise HTTPException(403, "Missing, expired or mismatched approval")
            generation = self.generation
        def aborted():
            with self.lock:
                return self.generation != generation or self.engine.stopped()
        if aborted():
            raise HTTPException(409, "STOP or revocation observed; read cancelled")
        try:
            owner, repo = scope[1].split("/", 1)
            if scope[0]=="public" and scope[2]=="audit":
                result=self.reader.read_public_audit(owner,repo,should_abort=aborted)
            elif scope[0]=="public" and scope[2]=="readme":
                result=self.reader.read_public_readme(owner,repo,should_abort=aborted)
            elif scope[0]=="public" and scope[2]!="metadata":
                result=self.reader.read_public_work(owner,repo,scope[2],should_abort=aborted)
            elif scope[0]=="public":
                result = self.reader.read_public_metadata(owner, repo, should_abort=aborted)
            else:
                result = self.reader.read_metadata(scope[0], owner, repo, should_abort=aborted)
        except VaultError:
            raise HTTPException(403, "Local grant absent or exact repository not authorized") from None
        except GitHubReadError:
            if aborted():
                raise HTTPException(409, "STOP or revocation observed; response discarded") from None
            raise HTTPException(502, "GitHub metadata read unavailable or invalid") from None
        with self.lock:
            if self.generation != generation or self.engine.stopped():
                raise HTTPException(409, "STOP or revocation observed; response discarded")
        return {**result, "status": "fetched", "credential_exposed": False}

    def google_capabilities(self):
        return {"providers": [{"provider": provider, "local_scope": values[0],
                "destination": values[1], "oauth_scope_recommended": values[3],
                "operation": "account_metadata", "status": "requires_owner_oauth_access_token"}
                for provider, values in OPERATIONS.items()],
                "network_used": False, "social": "mastodon_public_metadata_only", "oauth_provisioning": "manual_local_vault_only",
                "write_operations": False}

    @staticmethod
    def _google_scope(req):
        try:
            return ("google", req.provider, req.grant_id, account_identifier(req.account))
        except GoogleMetadataError:
            raise HTTPException(400, "Invalid exact account identifier") from None

    def google_preview(self, req: GoogleScope):
        scope = self._google_scope(req)
        local_scope, endpoint, fields, recommended = OPERATIONS[req.provider]
        with self.lock:
            self._running()
            if not any(r["grant_id"] == req.grant_id and r["connector"] == req.provider
                       and r["scopes"] == [local_scope] for r in self.metadata()["grants"]):
                raise HTTPException(403, "Exact read-only provider grant required")
            try:
                self.vault._read_for_adapter(req.grant_id, req.provider, req.account, local_scope)
            except VaultError:
                raise HTTPException(403, "Exact local account grant required") from None
            now = self.clock()
            self.pending = {k: v for k,v in self.pending.items() if v[1] > now}
            if len(self.pending) >= 32:
                raise HTTPException(429, "Too many pending approvals")
            token = secrets.token_urlsafe(32)
            self.pending[token] = (scope, now + 90, self.generation)
        return {"provider": req.provider, "grant_id": req.grant_id, "account": req.account,
                "operation": "GET account metadata", "destination": endpoint, "fields": fields,
                "oauth_scope_recommended": recommended,
                "approval_token": token, "expires_seconds": 90, "network_used": False,
                "authorization_note": "Only exact account identity is compared; no messages, files or events fetched."}

    def google_read(self, req: GoogleApprovedRead):
        scope = self._google_scope(req)
        with self.lock:
            self._running()
            value = self.pending.pop(req.approval_token, None)
            if value is None or value[0] != scope or value[1] <= self.clock() or value[2] != self.generation:
                raise HTTPException(403, "Missing, expired or mismatched approval")
            generation = self.generation
        def aborted():
            with self.lock:
                return self.generation != generation or self.engine.stopped()
        try:
            result = self.google_reader.read(req.provider, req.grant_id, req.account, should_abort=aborted)
        except VaultError:
            raise HTTPException(403, "Exact local grant unavailable") from None
        except GoogleMetadataError:
            if aborted():
                raise HTTPException(409, "STOP or revocation observed; response discarded") from None
            raise HTTPException(502, "Provider metadata unavailable, denied or mismatched") from None
        with self.lock:
            if aborted():
                raise HTTPException(409, "STOP or revocation observed; response discarded")
        return result

    def google_resource_health(self):
        grants=self.metadata()["grants"]
        return {"providers": [{"provider":p,"local_read_grants":sum(g["connector"]==p and g["scopes"]==[OPERATIONS[p][0]] for g in grants),
                               "remote_health":"not_checked","operation":"exact_resource_metadata","oauth_scopes_recommended":list(r[2])}
                              for p,r in RESOURCE.items()],
                "network_used":False,"credentials_exposed":False,"writes_supported":False}

    def google_resource_preview(self, req: GoogleResourceScope):
        try:
            endpoint,params,scopes=resource_target(req.provider,req.resource_id)
        except GoogleMetadataError:
            raise HTTPException(400,"Invalid exact resource ID") from None
        # Existing owner/account grant validation and expiry mechanism.
        base=self.google_preview(req)
        token=base["approval_token"]
        with self.lock:
            original=self.pending.get(token)
            if not original:
                raise HTTPException(409,"Approval cancelled")
            bound=(*original[0],req.resource_id)
            self.pending[token]=(bound,original[1],original[2])
        return {**base,"operation":"GET exact resource metadata","resource_id":req.resource_id,
                "identity_destination":base["destination"],"destination":endpoint,"query":params,
                "oauth_scopes_recommended":scopes,
                "authorization_note":"Verify identity, then read only approved resource metadata. No bodies, attachments, downloads, events lists or writes."}

    def google_resource_read(self, req: GoogleResourceApproved):
        try:
            resource_target(req.provider,req.resource_id)
        except GoogleMetadataError:
            raise HTTPException(400,"Invalid exact resource ID") from None
        scope=(*self._google_scope(req),req.resource_id)
        with self.lock:
            self._running()
            pending=self.pending.pop(req.approval_token,None)
            if not pending or pending[0]!=scope or pending[1]<=self.clock() or pending[2]!=self.generation:
                raise HTTPException(403,"Missing, expired or mismatched approval")
            generation=self.generation
        def aborted():
            with self.lock:
                return self.generation!=generation or self.engine.stopped()
        try:
            result=self.google_resource_reader.read_resource(req.provider,req.grant_id,req.account,req.resource_id,should_abort=aborted)
        except VaultError:
            raise HTTPException(403,"Exact local grant unavailable") from None
        except GoogleMetadataError:
            if aborted():
                raise HTTPException(409,"STOP or revocation observed; response discarded") from None
            raise HTTPException(502,"Provider resource unavailable, denied or mismatched") from None
        with self.lock:
            if aborted():
                raise HTTPException(409,"STOP or revocation observed; response discarded")
        return result

    def revoke(self, grant_id: str):
        if len(grant_id) != 32 or any(c not in "0123456789abcdef" for c in grant_id):
            raise HTTPException(400, "Invalid grant ID")
        with self.lock:
            try:
                revoked = self.vault.revoke(grant_id)
            except VaultError:
                raise HTTPException(503, "Local credential vault unavailable") from None
            self.invalidate()
        return {"revoked": revoked, "grant_id": grant_id, "network_used": False}


    def mastodon_preview(self,req:MastodonScope):
        from .social_public import handle,URL
        try:account=handle(req.account)
        except ValueError:raise HTTPException(422,"Use one exact local social username") from None
        with self.lock:
            self._running();now=self.clock()
            self.pending={k:v for k,v in self.pending.items() if v[1]>now}
            if len(self.pending)>=32:raise HTTPException(429,"Too many pending approvals")
            approval=secrets.token_urlsafe(32);self.pending[approval]=(("mastodon_public",account),now+90,self.generation)
        return {"account":account,"destination":URL,"operation":"GET public account metadata","approval_token":approval,"network_used":False,"write_performed":False}

    def mastodon_read(self,req:MastodonApproved):
        import httpx
        from .social_public import handle,read_public_account
        try:account=handle(req.account)
        except ValueError:raise HTTPException(422,"Use one exact local social username") from None
        with self.lock:
            self._running();entry=self.pending.get(req.approval_token)
            if not entry or entry[0]!=("mastodon_public",account) or entry[1]<=self.clock() or entry[2]!=self.generation:
                raise HTTPException(403,"Exact fresh social read approval required")
            self.pending.pop(req.approval_token);generation=self.generation
        def aborted():return self.generation!=generation or self.engine.stopped()
        try:
            result=read_public_account(account,aborted)
            if aborted():raise RuntimeError("Cancelled")
            return result
        except (ValueError,RuntimeError,httpx.HTTPError):
            raise HTTPException(503,"Public profile unavailable, invalid, or cancelled") from None
