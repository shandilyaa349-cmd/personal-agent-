import json
import os
from pathlib import Path
import tempfile
import unittest

from cryptography.fernet import Fernet
from local_agent.credential_vault import CredentialVault, VaultError, WindowsDPAPI


class SyntheticSecureProvider:
    """Test-only authenticated encryption provider; never selected in production."""
    available = True
    def __init__(self):
        self.cipher = Fernet(Fernet.generate_key())
    def protect(self, data):
        return self.cipher.encrypt(data)
    def unprotect(self, data):
        return self.cipher.decrypt(data)


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.provider = SyntheticSecureProvider()
        self.now = [100.0]
        self.vault = CredentialVault(self.root, _provider=self.provider, _clock=lambda: self.now[0])

    def approval(self):
        return self.vault.request_approval("gmail", "person@example.test", ["gmail.read"])["approval"]

    def grant(self):
        return self.vault.approve(self.approval(), "gmail", "person@example.test", ["gmail.read"], "synthetic-secret")

    def test_exact_approval_scope_account_and_replay(self):
        challenge = self.approval()
        for connector, account, scopes in [
            ("gmail", "different@example.test", ["gmail.read"]),
            ("gmail", "person@example.test", ["gmail.draft"]),
            ("github", "person@example.test", ["github.read"]),
        ]:
            with self.assertRaises(VaultError):
                self.vault.approve(challenge, connector, account, scopes, "synthetic-secret")
        grant = self.vault.approve(challenge, "gmail", "person@example.test", ["gmail.read"], "synthetic-secret")
        with self.assertRaises(VaultError):
            self.vault.approve(challenge, "gmail", "person@example.test", ["gmail.read"], "synthetic-secret")
        self.assertEqual(self.vault._read_for_adapter(grant["grant_id"], "gmail", "person@example.test", "gmail.read"), "synthetic-secret")
        with self.assertRaises(VaultError):
            self.vault._read_for_adapter(grant["grant_id"], "gmail", "person@example.test", "gmail.draft")
        with self.assertRaises(VaultError):
            self.vault._read_for_adapter(grant["grant_id"], "gmail", "different@example.test", "gmail.read")
        with self.assertRaises(VaultError):
            self.vault.request_approval("gmail", "person@example.test", ["*"])

    def test_encrypted_storage_redacted_metadata_restart_and_revoke(self):
        grant = self.grant()
        file = self.root / "credential_vault" / "grants.json"
        self.assertNotIn(b"synthetic-secret", file.read_bytes())
        self.assertNotIn(b"person@example.test", file.read_bytes())
        self.assertNotIn("ciphertext", json.dumps(self.vault.metadata()))
        self.assertNotIn("synthetic-secret", json.dumps(grant))
        restored = CredentialVault(self.root, _provider=self.provider)
        self.assertEqual(restored.metadata()["grants"], [grant])
        gid = grant["grant_id"]
        self.assertEqual(restored._read_for_adapter(gid, "gmail", "person@example.test", "gmail.read"), "synthetic-secret")
        self.assertTrue(restored.revoke(gid))
        self.assertFalse(restored.revoke(gid))
        with self.assertRaises(VaultError):
            restored._read_for_adapter(gid, "gmail", "person@example.test", "gmail.read")

    def test_expiry_and_scope_metadata_tampering(self):
        token = self.approval()
        self.now[0] += 121
        with self.assertRaises(VaultError):
            self.vault.approve(token, "gmail", "person@example.test", ["gmail.read"], "synthetic-secret")
        grant = self.grant()
        file = self.root / "credential_vault" / "grants.json"
        records = json.loads(file.read_text())
        records[grant["grant_id"]]["scopes"] = ["gmail.draft"]
        file.write_text(json.dumps(records))
        with self.assertRaises(VaultError):
            self.vault._read_for_adapter(grant["grant_id"], "gmail", "person@example.test", "gmail.draft")

    @unittest.skipIf(os.name == "nt", "Unsupported-platform test")
    def test_production_non_windows_fails_closed(self):
        vault = CredentialVault(self.root)
        self.assertFalse(vault.available())
        self.assertEqual(vault.metadata(), {"available": False, "grants": []})
        with self.assertRaises(VaultError):
            vault.request_approval("gmail", "person@example.test", ["gmail.read"])
        self.assertFalse((self.root / "credential_vault").exists())

    @unittest.skipUnless(os.name == "nt", "Actual Windows CurrentUser DPAPI")
    def test_real_windows_dpapi_roundtrip_and_reopen(self):
        provider = WindowsDPAPI()
        blob = provider.protect(b"synthetic-os-credential")
        self.assertNotIn(b"synthetic-os-credential", blob)
        self.assertEqual(provider.unprotect(blob), b"synthetic-os-credential")
        with self.assertRaises(VaultError):
            provider.unprotect(blob[:-1] + bytes([blob[-1] ^ 128]))
        vault = CredentialVault(self.root)
        approval = vault.request_approval("github", "example.test", ["github.read"])["approval"]
        grant = vault.approve(approval, "github", "example.test", ["github.read"], "synthetic-private-token")
        restored = CredentialVault(self.root)
        self.assertEqual(restored._read_for_adapter(grant["grant_id"], "github", "example.test", "github.read"), "synthetic-private-token")
        self.assertTrue(restored.revoke(grant["grant_id"]))
        self.assertEqual(restored.metadata()["grants"], [])
