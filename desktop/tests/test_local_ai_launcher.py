import hashlib
import io
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launch_local_ai as ai


class FakeResponse(io.BytesIO):
    def geturl(self):
        return "https://example.invalid/file"


class LocalAiTests(unittest.TestCase):
    def test_official_model_pin_matches_revision_metadata(self):
        self.assertEqual(ai.MODEL[1],"74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db")

    def test_isolated_python_explicit_import_path(self):
        script = Path(ai.__file__).resolve()
        # Reproduce the embedded-Python omission of the script directory.
        code = "import runpy; n=runpy.run_path(" + repr(str(script)) + "); assert n['launch'].__file__ == " + repr(str(script.with_name("launch.py")))
        result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_module_launch_command_has_explicit_package(self):
        if sys.platform == "win32":
            self.skipTest("No launch on Windows in automated unit tests")
        root = Path(ai.__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, "-I", "-c", "import sys,runpy;sys.path.insert(0,"+repr(str(root))+");runpy.run_module('desktop.launch_local_ai',run_name='__main__')"],capture_output=True,text=True)
        # On Windows this module would start downloads, so run only on non-Windows.
        self.assertEqual(result.returncode, 1)
        self.assertIn("Windows x64 only",result.stdout)

    def test_download_validates_before_promotion(self):
        payload = b"sample"
        spec = ("https://example.invalid/file", hashlib.sha256(payload).hexdigest(), len(payload))
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "model.gguf"
            with patch.object(ai.urllib.request, "urlopen", return_value=FakeResponse(payload)):
                ai.download(target, spec)
            self.assertTrue(ai.verified(target, spec))
            self.assertEqual(list(Path(temp).iterdir()), [target])

    def test_checksum_failure_retains_original(self):
        spec = ("https://example.invalid/file", "a"*64, 6)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "model.gguf"
            target.write_bytes(b"old")
            with patch.object(ai.urllib.request, "urlopen", return_value=FakeResponse(b"sample")):
                with self.assertRaises(RuntimeError):
                    ai.download(target, spec)
            self.assertEqual(target.read_bytes(), b"old")
            self.assertEqual(list(Path(temp).iterdir()), [target])

    def test_runtime_extract_rejects_bad_path(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "bad.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../llama-server.exe", b"invalid")
            with self.assertRaises(RuntimeError):
                ai.extract_runtime(archive, Path(temp) / "runtime")

    def test_runtime_exact_server(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "safe.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("build/llama-server.exe", b"not a real binary")
            result = ai.extract_runtime(archive, Path(temp) / "runtime")
            self.assertEqual(result.name, "llama-server.exe")
            self.assertTrue(result.is_file())


if __name__ == "__main__":
    unittest.main()
