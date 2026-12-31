"""Pinned model selection; no cloud request or inference process in unit tests."""
import ctypes
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from desktop import launch_local_ai as ai


class ModelSelectorTests(unittest.TestCase):
    def test_default_legacy_pin_and_alias_unchanged(self):
        self.assertEqual(ai.DEFAULT_MODEL, "qwen2.5-0.5b")
        self.assertEqual(ai.model_choice()["spec"], ai.MODEL)
        self.assertEqual(ai.model_choice()["alias"], "qwen-local")
        self.assertEqual(ai.model_choice()["extra_args"], ())

    def test_official_immutable_alternatives(self):
        for model_id, revision, sha, size in (
            ("qwen3-0.6b", "23749fefcc72300e3a2ad315e1317431b06b590a",
             "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031", 639446688),
            ("qwen3-1.7b", "90862c4b9d2787eaed51d12237eafdfe7c5f6077",
             "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a", 1834426016),
        ):
            url, digest, actual_size = ai.model_choice(model_id)["spec"]
            self.assertTrue(url.startswith("https://huggingface.co/Qwen/"))
            self.assertIn("/resolve/"+revision+"/", url)
            self.assertEqual((digest, actual_size), (sha, size))
        with self.assertRaises(ValueError):
            ai.model_choice("https://example.invalid/custom")

    def test_memory_gate_per_model(self):
        mib = 1024**2
        for model_id, min_mib in (
            (ai.DEFAULT_MODEL, 1536), ("qwen3-0.6b", 2304), ("qwen3-1.7b", 4608)
        ):
            with self.assertRaises(RuntimeError):
                ai.model_budget({"available_bytes":min_mib*mib-1},model_id=model_id)
            self.assertEqual(ai.model_budget({"available_bytes":min_mib*mib},model_id=model_id)["available_bytes"], min_mib*mib)

    def test_exact_loopback_alias_and_non_thinking_flags(self):
        budget = {"context":768,"threads":2}
        default = ai.model_server_args("llama-server.exe","model.gguf","access",18087,budget)
        new = ai.model_server_args("llama-server.exe","model.gguf","access",18087,budget,"qwen3-0.6b")
        self.assertEqual(default[default.index("--alias")+1], "qwen-local")
        self.assertEqual(new[new.index("--alias")+1], "qwen3-0.6b-local")
        self.assertEqual(new[new.index("--host")+1], "127.0.0.1")
        self.assertEqual(new[new.index("--reasoning-budget")+1], "0")
        self.assertEqual(new[new.index("--chat-template-kwargs")+1], '{"enable_thinking":false}')
        self.assertIn("--api-key-file", new)
        self.assertNotIn("--reasoning-budget", default)

    def test_existing_isolated_preview_model_refuses_new_launch(self):
        with patch.object(ai.launch,"port_free",side_effect=lambda p:p!=18089):
            with self.assertRaises(RuntimeError):
                ai.require_available_ports(18087,8783)
        with patch.object(ai.launch,"port_free",return_value=True):
            ai.require_available_ports(18087,8783)

    def test_install_decline_no_download_or_process(self):
        with tempfile.TemporaryDirectory() as temp:
            cache=Path(temp)/"models"
            with patch.object(ai,"verified",return_value=False), patch.object(ai,"download") as download, patch.object(ai.shutil,"disk_usage",return_value=type("Disk",(),{"free":4*1024**3})()), patch("builtins.input",return_value="n"), patch.object(ai.subprocess,"Popen") as process:
                self.assertIsNone(ai.install_assets(cache,"qwen3-0.6b"))
                download.assert_not_called()
                process.assert_not_called()

    def test_install_reuses_default_and_writes_selected_filename_only(self):
        with tempfile.TemporaryDirectory() as temp:
            cache=Path(temp)/"models"
            state=set()
            def verified(path,spec):
                return path.name in state
            def download(path,spec):
                self.assertEqual(path.name, ai.model_choice("qwen3-0.6b")["filename"])
                self.assertEqual(spec, ai.model_choice("qwen3-0.6b")["spec"])
                state.add(path.name)
            state.add("llama-b13815-bin-win-cpu-x64.zip")
            with patch.object(ai,"verified",side_effect=verified), patch.object(ai,"download",side_effect=download) as dl, patch.object(ai.shutil,"disk_usage",return_value=type("Disk",(),{"free":4*1024**3})()), patch("builtins.input",return_value="y"):
                archive, model=ai.install_assets(cache,"qwen3-0.6b")
                self.assertEqual(model.name,"Qwen3-0.6B-Q8_0.gguf")
                self.assertEqual(dl.call_count,1)

    def test_low_disk_refuses_before_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(ai,"verified",return_value=False), patch.object(ai,"download") as download, patch.object(ai.shutil,"disk_usage",return_value=type("Disk",(),{"free":1})()), patch("builtins.input") as input_:
                with self.assertRaises(RuntimeError):
                    ai.install_assets(Path(temp)/"models","qwen3-0.6b")
                download.assert_not_called()
                input_.assert_not_called()

    def test_list_models_never_downloads_or_launches(self):
        with patch("sys.argv",["launcher","--list-models"]), patch.object(ai,"install_assets") as install, patch.object(ai.subprocess,"Popen") as process:
            self.assertEqual(ai.main(),0)
            install.assert_not_called()
            process.assert_not_called()


    @staticmethod
    def _spec(value):
        return ("https://example.invalid/fixture", hashlib.sha256(value).hexdigest(), len(value))

    def _synthetic_assets(self, cache):
        cache.mkdir(parents=True)
        archive = cache / "llama-b13815-bin-win-cpu-x64.zip"
        model = cache / ai.model_choice("qwen3-0.6b")["filename"]
        archive.write_bytes(b"synthetic archive bytes")
        model.write_bytes(b"synthetic model bytes")
        choices = dict(ai.MODEL_CHOICES)
        choices["qwen3-0.6b"] = dict(choices["qwen3-0.6b"], spec=self._spec(model.read_bytes()))
        return archive, model, self._spec(archive.read_bytes()), choices

    @unittest.skipUnless(os.name == "nt", "Windows short-name aliases only")
    def test_native_short_alias_parent_and_model_file_accepted(self):
        with tempfile.TemporaryDirectory(prefix="model-cache-alias-regression-") as folder:
            parent = Path(folder).resolve() / "long-model-cache-storage"
            archive, model, spec, choices = self._synthetic_assets(parent / "models")
            get_short = ctypes.WinDLL("kernel32").GetShortPathNameW
            get_short.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
            get_short.restype = ctypes.c_uint32
            def short(path):
                buffer = ctypes.create_unicode_buffer(32768)
                length = get_short(str(path), buffer, len(buffer))
                if not length or length >= len(buffer) or Path(buffer.value) == path:
                    self.skipTest("Host filesystem does not provide native 8.3 aliases")
                return Path(buffer.value)
            parent_alias = short(parent)
            file_alias = short(model)
            self.assertNotEqual(parent_alias, parent_alias.resolve())
            self.assertNotEqual(file_alias, file_alias.resolve())
            self.assertTrue(parent_alias.samefile(parent))
            self.assertTrue(file_alias.samefile(model))
            with patch.object(ai, "RUNTIME", spec), patch.object(ai, "MODEL_CHOICES", choices), patch.object(ai, "download") as download, patch("builtins.input") as input_:
                self.assertEqual(ai.install_assets(parent_alias / "models", "qwen3-0.6b"), (archive, model))
                self.assertTrue(ai.verified(file_alias, choices["qwen3-0.6b"]["spec"]))
                self.assertEqual(ai.digest(file_alias), choices["qwen3-0.6b"]["spec"][1])
                download.assert_not_called()
                input_.assert_not_called()

    def test_real_hardlinked_cache_asset_rejected_before_read_or_download(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cache = root / "models"
            cache.mkdir()
            original = root / "ordinary-model"
            original.write_bytes(b"synthetic model bytes")
            linked = cache / ai.model_choice("qwen3-0.6b")["filename"]
            os.link(original, linked)
            self.assertEqual(original.stat().st_nlink, 2)
            with patch.object(ai, "download") as download, patch("builtins.input") as input_:
                with self.assertRaisesRegex(RuntimeError, "linked"):
                    ai.install_assets(cache, "qwen3-0.6b")
                download.assert_not_called()
                input_.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "linked"):
                ai.verified(linked, self._spec(original.read_bytes()))
            with patch.object(ai.urllib.request, "urlopen") as network:
                with self.assertRaisesRegex(RuntimeError, "linked"):
                    ai.download(linked, self._spec(original.read_bytes()))
                network.assert_not_called()
            self.assertEqual(original.read_bytes(), b"synthetic model bytes")
            self.assertTrue(linked.samefile(original))

    def test_real_directory_junction_or_symlink_cache_parent_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            target = root / "target"
            archive, model, spec, choices = self._synthetic_assets(target / "models")
            linked = root / "linked"
            if os.name == "nt":
                result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(linked), str(target)],
                                        capture_output=True, timeout=10)
                if result.returncode != 0:
                    self.skipTest("Host does not permit creation of test directory junction")
            else:
                linked.symlink_to(target, target_is_directory=True)
            try:
                self.assertTrue((linked / "models" / model.name).samefile(model))
                with patch.object(ai, "RUNTIME", spec), patch.object(ai, "MODEL_CHOICES", choices), patch.object(ai, "download") as download, patch("builtins.input") as input_:
                    self.assertEqual(ai.install_assets(target / "models", "qwen3-0.6b"), (archive, model))
                    with self.assertRaisesRegex(RuntimeError, "redirected"):
                        ai.install_assets(linked / "models", "qwen3-0.6b")
                    download.assert_not_called()
                    input_.assert_not_called()
                with self.assertRaisesRegex(RuntimeError, "redirected"):
                    ai.verified(linked / "models" / model.name, choices["qwen3-0.6b"]["spec"])
                self.assertEqual(model.read_bytes(), b"synthetic model bytes")
            finally:
                if os.name == "nt":
                    os.rmdir(linked)
                else:
                    linked.unlink()


if __name__ == "__main__":
    unittest.main()
