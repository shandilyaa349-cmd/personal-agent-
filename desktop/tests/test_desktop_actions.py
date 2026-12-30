import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from local_agent import desktop_actions as actions


class TestDesktopActions(unittest.TestCase):

    def test_unknown_never_dispatches(self):
        with patch.object(actions.subprocess, "Popen") as spawn:
            result = actions.execute_desktop_action("cmd.exe && whoami", pathlib.Path.cwd())
            self.assertEqual(result["status"], "failed")
            spawn.assert_not_called()

    def test_unsupported_non_windows_is_real_platform_gate(self):
        if sys.platform == "win32":
            self.skipTest("Real non-Windows gate only")
        with patch.object(actions.subprocess, "Popen") as spawn:
            result = actions.execute_desktop_action("open_notepad", pathlib.Path.cwd())
            self.assertEqual(result["status"], "unsupported")
            spawn.assert_not_called()

    def _mock_dispatch(self, action, exe_name, code=None):
        with tempfile.TemporaryDirectory() as temp:
            base = pathlib.Path(temp).resolve()
            system = base / "system"
            windows = base / "windows"
            data = base / "data"
            for p in (system, windows, data):
                p.mkdir()
            exe = (windows if action in ("open_workspace", "open_files") else system) / exe_name
            exe.touch()
            proc = Mock()
            proc.poll.return_value = code
            with patch.object(actions.sys, "platform", "win32"), patch.object(actions, "_windows_directories", return_value=(system, windows)), patch.object(actions.subprocess, "Popen", return_value=proc) as spawn:
                result = actions.execute_desktop_action(action, data)
            args = [str(exe)]
            if action in ("open_workspace","open_files"):
                leaf = "artifacts" if action == "open_workspace" else "workspace"
                args.append(str(data / leaf))
                self.assertTrue((data / leaf).is_dir())
            self.assertEqual(spawn.call_args.args[0], args)
            self.assertEqual(spawn.call_args.kwargs["executable"], str(exe))
            self.assertFalse(spawn.call_args.kwargs["shell"])
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(system))
            return result

    def test_mock_notepad(self):
        self.assertEqual(self._mock_dispatch("open_notepad", "notepad.exe")["status"], "dispatched")

    def test_mock_calculator(self):
        self.assertEqual(self._mock_dispatch("open_calculator", "calc.exe", 0)["status"], "dispatched")

    def test_mock_paint_fixed_binary(self):
        self.assertEqual(self._mock_dispatch("open_paint", "mspaint.exe")["status"], "dispatched")

    def test_mock_charmap_fixed_binary(self):
        self.assertEqual(self._mock_dispatch("open_charmap", "charmap.exe")["status"], "dispatched")

    def test_mock_files_exact_path(self):
        self.assertEqual(self._mock_dispatch("open_files", "explorer.exe")["status"], "dispatched")

    def test_mock_workspace_exact_path(self):
        self.assertEqual(self._mock_dispatch("open_workspace", "explorer.exe")["status"], "dispatched")

    def test_mock_nonzero_exit_is_failed(self):
        result = self._mock_dispatch("open_notepad", "notepad.exe", 2)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["dispatched"])

    def test_mock_missing_system_binary(self):
        with tempfile.TemporaryDirectory() as temp:
            base = pathlib.Path(temp)
            with patch.object(actions.sys,"platform","win32"), patch.object(actions,"_windows_directories",return_value=(base,base)), patch.object(actions.subprocess,"Popen") as spawn:
                result = actions.execute_desktop_action("open_calculator", base)
            self.assertEqual(result["status"], "failed")
            spawn.assert_not_called()

    def test_root_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            base=pathlib.Path(temp).resolve(); data=base/"data"; data.mkdir()
            alias=base/"alias"
            try: alias.symlink_to(data,target_is_directory=True)
            except OSError: self.skipTest("file-system symlink unavailable")
            with self.assertRaises(OSError): actions._workspace(alias,"workspace")

    def test_workspace_reparse_flag_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            base=pathlib.Path(temp).resolve()
            actual=base.lstat()
            from types import SimpleNamespace
            fake=SimpleNamespace(st_mode=actual.st_mode,st_file_attributes=0x400)
            with patch.object(pathlib.Path,"lstat",return_value=fake), patch.object(pathlib.Path,"is_symlink",return_value=False):
                self.assertFalse(actions._plain_directory(base))

    def test_workspace_symlink_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            base = pathlib.Path(temp).resolve()
            data = base / "data"; data.mkdir()
            other = base / "other"; other.mkdir()
            try:
                (data / "artifacts").symlink_to(other, target_is_directory=True)
            except OSError:
                self.skipTest("file-system symlink unavailable")
            with self.assertRaises(OSError):
                actions._workspace(data)


if __name__ == "__main__":
    unittest.main()
