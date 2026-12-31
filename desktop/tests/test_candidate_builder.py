from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from desktop import build_windows_candidate as builder
from desktop import preview_launch as launch

class CandidateBuilderTests(unittest.TestCase):
    def test_rejects_unsafe_windows_paths(self):
        for name in ("../escape","/absolute","C:/absolute","safe\\escape","NUL.txt","folder/trailing.","folder//file"):
            with self.subTest(name=name),self.assertRaises(ValueError):builder.safe_path(name)
    def test_private_files_rejected(self):
        for name in ("local_agent/access.token","web/out/secret.key","local_agent/data.sqlite","local_agent/.env","local_agent/models/a.gguf"):
            self.assertTrue(builder.private_path(name))
        self.assertTrue(builder.tracked_source("local_agent/app.py"))
        self.assertTrue(builder.tracked_source("web/scripts/prepare-pdf-worker.mjs"))
        self.assertFalse(builder.tracked_source("local_agent/tests/test_private.py"))
    def test_prior_wrong_hash_fails_before_read(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/"wrong.zip";path.write_bytes(b"not an archive")
            with self.assertRaisesRegex(RuntimeError,"SHA-256 mismatch"):builder.runtime_entries(path)
    def test_zip_byte_verification(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/"test.zip"
            entries={"web/out/index.html":b"<html>fixture</html>"}
            with zipfile.ZipFile(path,"w") as archive:
                for name,data in entries.items():archive.writestr(builder.zip_info(name),data)
            self.assertEqual(builder.validate_zip(path,entries),builder.sha_file(path))
            with self.assertRaises(RuntimeError):builder.validate_zip(path,{"web/out/index.html":b"changed"})
    def test_preview_directory_and_environment(self):
        with tempfile.TemporaryDirectory() as temporary,patch.dict("os.environ",{"LOCALAPPDATA":temporary,"PERSONAL_AGENT_OLLAMA_MODEL":"private","PERSONAL_AGENT_DATA_DIR":"stable","ANSU_CHROMIUM_PATH":"unapproved"}):
            self.assertEqual(launch.preview_data_dir().name,"PersonalAgentOS-preview-v13")
            self.assertNotIn("PERSONAL_AGENT_DATA_DIR",launch.environment())
            self.assertNotIn("PERSONAL_AGENT_OLLAMA_MODEL",launch.environment())
            self.assertNotIn("ANSU_CHROMIUM_PATH",launch.environment())
        with tempfile.TemporaryDirectory(prefix="personal-agent-candidate-test-") as temporary:
            self.assertEqual(launch.test_data_dir(str(Path(temporary)/"private")),Path(temporary).resolve()/"private")
            with self.assertRaises(ValueError):launch.test_data_dir(str(Path(temporary)/"stable"))

if __name__=="__main__":unittest.main()
