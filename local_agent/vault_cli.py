"""Interactive owner provisioning; never accept a secret as CLI arg or env var.

Run with the same Windows user and data directory as the app. These commands
do not contact any connector or confirm account ownership. The read adapter
must separately enforce exact user-approved resource and operation.
"""
from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path
import sys
import warnings

from .credential_vault import CredentialVault, SCOPES, VaultError
from .github_readonly import repository_target, GitHubReadError


def _interactive():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise VaultError("Interactive terminal required for changes")


def _offer(vault):
    _interactive()
    connector = input("Connector (" + ", ".join(sorted(SCOPES)) + "): ").strip()
    if connector not in SCOPES:
        raise VaultError("Unknown connector")
    if connector == "github":
        owner = input("Exact GitHub repository owner: ").strip()
        repo = input("Exact GitHub repository name: ").strip()
        account = repository_target(owner, repo)
    else:
        account = input("Exact account identifier: ").strip()
    scopes = [v.strip() for v in input("Scopes (" + ", ".join(sorted(SCOPES[connector])) + "): ").split(",")]
    challenge = vault.request_approval(connector, account, scopes)
    print("Local grant only:", challenge["connector"], challenge["scopes"], challenge["account_hint"])
    print("This does not contact or verify an account.")
    if input("Type APPROVE to store a credential locally: ") != "APPROVE":
        print("Cancelled; no grant stored.")
        return
    # Never allow getpass fallback echo on a terminal that cannot disable echo.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        credential = getpass.getpass("Credential (hidden): ")
    grant = vault.approve(challenge["approval"], connector, account, scopes, credential)
    print(json.dumps(grant))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Personal Agent OS local connector vault")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".personal-agent-os")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("grant")
    revoke = sub.add_parser("revoke")
    revoke.add_argument("grant_id")
    args = parser.parse_args(argv)
    vault = CredentialVault(args.data_dir)
    try:
        if args.command == "list":
            print(json.dumps(vault.metadata()))
        elif args.command == "grant":
            _offer(vault)
        else:
            _interactive()
            if input("Type REVOKE to remove this local grant: ") != "REVOKE":
                print("Cancelled; no change.")
                return 0
            print("Revoked" if vault.revoke(args.grant_id) else "Grant not found")
        return 0
    except (VaultError, GitHubReadError, getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        print("Vault operation unavailable, cancelled, or invalid. No credential printed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
