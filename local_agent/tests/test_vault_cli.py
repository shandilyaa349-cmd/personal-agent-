import contextlib
import io
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from local_agent.credential_vault import CredentialVault
from local_agent.tests.test_credential_vault import SyntheticSecureProvider
from local_agent.vault_cli import main


class VaultCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.vault = CredentialVault(self.root, _provider=SyntheticSecureProvider())

    def run_cli(self, argv, responses=(), tty=True):
        out, err = io.StringIO(), io.StringIO()
        with patch("local_agent.vault_cli.CredentialVault", return_value=self.vault), \
                patch("local_agent.vault_cli.sys.stdin.isatty", return_value=tty), \
                patch("local_agent.vault_cli.sys.stdout.isatty", return_value=tty), \
                patch("builtins.input", side_effect=responses), \
                patch("local_agent.vault_cli.getpass.getpass", return_value="synthetic-secret") as hidden, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            # redirect_stdout is applied after the tty patch; replace redirected isatty explicitly.
            with patch.object(out, "isatty", return_value=tty):
                code = main(argv)
        self.assertNotIn("synthetic-secret", out.getvalue()+err.getvalue())
        return code, hidden.call_count

    def test_owner_exact_grant_hidden_input_and_revoke(self):
        code, prompts = self.run_cli(["grant"], ["github","Example","Demo","github.read","APPROVE"])
        self.assertEqual((code,prompts), (0,1))
        [grant] = self.vault.metadata()["grants"]
        self.assertEqual(self.vault._read_for_adapter(grant["grant_id"],"github","example/demo","github.read"), "synthetic-secret")
        self.assertEqual(self.run_cli(["revoke",grant["grant_id"]], ["REVOKE"]), (0,0))
        self.assertEqual(self.vault.metadata()["grants"], [])

    def test_noninteractive_and_declined_dont_ask_for_secret(self):
        self.assertEqual(self.run_cli(["grant"], tty=False), (1,0))
        self.assertEqual(self.run_cli(["grant"], ["github","Example","Demo","github.read","DENY"]), (0,0))
        self.assertEqual(self.vault.metadata()["grants"], [])
