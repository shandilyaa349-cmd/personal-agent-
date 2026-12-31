"""Regression for actual Windows 8.3 alias vs genuine reparse path."""
import ctypes
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local_agent import llama
from local_agent.private_file_guard import read_private_file
from local_agent.engine import private_file


class PrivateFileAliasTests(unittest.TestCase):
    @unittest.skipUnless(os.name=="nt","Windows short-name aliases only")
    def test_native_short_alias_model_key_and_hardlink_denial(self):
        with tempfile.TemporaryDirectory(prefix="credential-alias-regression-") as folder:
            root=Path(folder).resolve()
            key=root/"synthetic-credential-file.txt"
            value="SyntheticPrivateAzABc_defGhiJkLmNopQrs"
            key.write_text(value)
            get_short=ctypes.WinDLL("kernel32").GetShortPathNameW
            get_short.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint32]
            get_short.restype=ctypes.c_uint32
            buffer=ctypes.create_unicode_buffer(32768)
            length=get_short(str(key),buffer,len(buffer))
            if not length or length>=len(buffer) or Path(buffer.value)==key:
                self.skipTest("Host filesystem does not provide native 8.3 aliases")
            alias=Path(buffer.value)
            self.assertNotEqual(alias.resolve(),alias)
            self.assertTrue(alias.samefile(key))
            self.assertEqual(read_private_file(alias),value.encode())
            with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(alias)}):
                self.assertEqual(llama.configured_key(),value)
            self.assertEqual(private_file(alias,b"unused"),value.encode())
            other=root/"synthetic-hardlink"
            os.link(key,other)
            with self.assertRaisesRegex(ValueError,"Unsafe local credential"):
                read_private_file(alias)
            self.assertEqual(key.read_bytes(),value.encode())
            self.assertEqual(key.stat().st_nlink,2)

    def test_directory_link_or_junction_parent_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            target=root/"target"
            target.mkdir()
            value=b"SyntheticPrivateAzABc_defGhiJkLmNopQrs"
            (target/"key").write_bytes(value)
            linked=root/"linked"
            if os.name=="nt":
                # Unprivileged NTFS directory junction, synthetic fixture only.
                result=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(linked),str(target)],
                                      capture_output=True,timeout=10)
                if result.returncode!=0:
                    self.skipTest("Host does not permit creation of test directory junction")
            else:
                linked.symlink_to(target,target_is_directory=True)
            try:
                self.assertEqual(read_private_file(target/"key"),value)
                self.assertTrue((linked/"key").samefile(target/"key"))
                with self.assertRaisesRegex(ValueError,"Unsafe local credential"):
                    read_private_file(linked/"key")
                self.assertEqual((target/"key").read_bytes(),value)
            finally:
                if os.name=="nt":
                    os.rmdir(linked)
                else:
                    linked.unlink()


if __name__=="__main__":
    unittest.main()
