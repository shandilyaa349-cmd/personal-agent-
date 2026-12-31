"""Pinned model selection; no cloud request or inference process in unit tests."""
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


if __name__ == "__main__":
    unittest.main()
