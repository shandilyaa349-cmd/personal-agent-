import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from local_agent import llama

class LocalPortTests(unittest.TestCase):
    def test_port_override_is_numeric_loopback_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            key=Path(tmp)/"model.access"
            key.write_text("a"*40)
            with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(key),"PERSONAL_AGENT_STREAM_LLAMA_PORT":"18082"}):
                def handler(req):
                    self.assertEqual(str(req.url),"http://127.0.0.1:18082/v1/chat/completions")
                    return httpx.Response(200,json={"choices":[{"message":{"content":"Synthetic response"}}]})
                self.assertEqual(llama.draft("Synthetic prompt","test",httpx.MockTransport(handler)),"Synthetic response")
            for invalid in ("https://remote.test", "127.0.0.1:18082", "80","65536","18082/path"):
                with patch.dict(os.environ,{"PERSONAL_AGENT_STREAM_LLAMA_PORT":invalid}):
                    with self.assertRaises(ValueError):llama.configured_port()
