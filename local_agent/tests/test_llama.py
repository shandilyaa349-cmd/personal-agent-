import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from local_agent import llama
from local_agent.app import create_app

class LlamaTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.keyfile=Path(self.folder.name)/"key"
        self.key="synthetic_test_key_" + "A"*32
        self.keyfile.write_text(self.key+"\n")
        key_env=patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(self.keyfile)})
        key_env.start()
        self.addCleanup(key_env.stop)

    def test_config(self):
        with patch.dict(os.environ, {"PERSONAL_AGENT_LLAMA_MODEL": ""}):
            self.assertIsNone(llama.configured_model())
        for model in ("https://example.com", "remote:cloud"):
            with patch.dict(os.environ, {"PERSONAL_AGENT_LLAMA_MODEL": model}):
                with self.assertRaises(ValueError): llama.configured_model()
    def test_key_required_and_bounded(self):
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"local","PERSONAL_AGENT_LLAMA_API_KEY_FILE":""}):
            with self.assertRaises(ValueError): llama.configured_model()
        for value in ("short","A"*1025,"A"*40+"\n"+"B"*40):
            self.keyfile.write_text(value)
            with self.assertRaises(ValueError): llama.configured_key()
        self.keyfile.unlink()
        with self.assertRaises(ValueError): llama.configured_key()
    def test_no_redirect_followed(self):
        seen=[]
        def handler(request):
            seen.append(str(request.url))
            return httpx.Response(302,headers={"Location":"https://example.com"})
        with self.assertRaises(httpx.HTTPStatusError):
            llama.draft("Hello","local",httpx.MockTransport(handler))
        self.assertEqual(seen,["http://127.0.0.1:8081/v1/chat/completions"])
    def test_mock_transport(self):
        def handler(request):
            self.assertEqual(str(request.url),"http://127.0.0.1:8081/v1/chat/completions")
            self.assertEqual(request.headers.get("Authorization"),"Bearer "+self.key)
            import json
            payload=json.loads(request.content)
            self.assertNotIn("tools",payload)
            self.assertNotIn("response_format",payload)
            self.assertEqual(payload["model"],"local-gguf")
            self.assertEqual(payload["messages"][1],{"role":"user","content":"Hello"})
            return httpx.Response(200,json={"choices":[{"message":{"content":"A safe draft."}}]})
        self.assertEqual(llama.draft("Hello","local-gguf",httpx.MockTransport(handler)),"A safe draft.")
    def test_schema_planning_mode_only(self):
        def handler(request):
            self.assertEqual(str(request.url),"http://127.0.0.1:8081/v1/chat/completions")
            self.assertEqual(request.headers.get("Authorization"),"Bearer "+self.key)
            import json
            payload=json.loads(request.content)
            self.assertEqual(payload["response_format"],{"type":"json_object","schema":{"type":"array","minItems":0,"maxItems":8,"items":{"type":"string","minLength":1,"maxLength":2000}}})
            self.assertNotIn("tools",payload)
            self.assertEqual(payload["temperature"],0.0)
            return httpx.Response(200,json={"choices":[{"message":{"content":'["note: Example"]'}}]})
        self.assertEqual(llama.draft("Propose a note","local",httpx.MockTransport(handler),planning=True),'["note: Example"]')
    def test_reject_bad_response_and_tools(self):
        for data in ([],{"choices":[]},{"choices":[{"message":{"content":20}}]},{"choices":[{"message":{"content":"Text","tool_calls":[{"id":"tool"}]}}]}):
            with self.assertRaises(RuntimeError):
                llama.draft("Hello","local",httpx.MockTransport(lambda r:httpx.Response(200,json=data)))
    def test_provider_selection_and_no_action(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            c=TestClient(app)
            auth={"Authorization":"Bearer "+app.state.engine.token}
            with patch.dict(os.environ, {"PERSONAL_AGENT_LLAMA_MODEL":"local-gguf","PERSONAL_AGENT_OLLAMA_MODEL":""}),patch("local_agent.llama.draft",return_value="Safe draft") as mocked:
                health=c.get("/api/health").json()
                self.assertEqual(health["model_provider"],"llama.cpp")
                self.assertEqual(health["model_status"],"not_checked")
                self.assertEqual(c.post("/api/chat",json={"text":"Hello"},headers=auth).json(),{"draft":"Safe draft","model":"local-gguf","executed":False,"provider":"llama.cpp"})
                mocked.assert_called_once_with("Hello","local-gguf")
                self.assertEqual(c.get("/api/health").json()["model_status"],"responded")
                self.assertEqual(c.get("/api/dashboard",headers=auth).json()["tasks"],[])
            with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"local-gguf","PERSONAL_AGENT_OLLAMA_MODEL":"other"}):
                self.assertEqual(c.get("/api/health").json()["model_status"],"invalid_configuration")
                self.assertEqual(c.post("/api/chat",json={"text":"Hello"},headers=auth).status_code,400)
