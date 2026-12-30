from __future__ import annotations
import importlib.util
from pathlib import Path
import socket
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("launch", Path(__file__).resolve().parents[1] / "launch.py")
launch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launch)


class LauncherTests(unittest.TestCase):
    def test_loopback_only(self):
        self.assertEqual(launch.URL, "http://127.0.0.1:8765/")
        self.assertTrue(launch.venv_interpreter().is_absolute())
        self.assertEqual(launch.data_dir().name, "PersonalAgentOS")

    def test_refuse_occupied_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            self.assertFalse(launch.port_free(s.getsockname()[1]))

    def test_never_stop_unowned_server(self):
        proc = Mock()
        proc.poll.return_value = 0
        launch.terminate_owned(proc)
        proc.terminate.assert_not_called()

    def test_stop_owned_process(self):
        proc = Mock()
        proc.poll.return_value = None
        launch.terminate_owned(proc)
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=8)

    def test_readiness_stops_if_child_exited(self):
        proc = Mock()
        proc.poll.return_value = 1
        with patch.object(launch.OPENER, "open") as req:
            self.assertFalse(launch.readiness(proc))
            req.assert_not_called()


if __name__ == "__main__":
    unittest.main()
