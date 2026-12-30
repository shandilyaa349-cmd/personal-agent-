import unittest
import os
from unittest.mock import patch
import httpx
from local_agent import ollama

class OllamaTests(unittest.TestCase):
    def test_config_opt_in_only(self):
        with patch.dict(os.environ, {"PERSONAL_AGENT_OLLAMA_MODEL": ""}):
            self.assertIsNone(ollama.configured_model())
        with patch.dict(os.environ, {"PERSONAL_AGENT_OLLAMA_MODEL": "https://example.com/model"}):
            with self.assertRaises(ValueError): ollama.configured_model()
    def test_cloud_model_rejected(self):
        with patch.dict(os.environ, {"PERSONAL_AGENT_OLLAMA_MODEL":"model:cloud"}):
            with self.assertRaises(ValueError): ollama.configured_model()
    def test_malformed_response(self):
        with self.assertRaises(RuntimeError):
            ollama.draft("Write a greeting","fake",httpx.MockTransport(lambda r:httpx.Response(200,json=[])))
    def test_http_adapter_mock_only(self):
        def handler(request):
            self.assertEqual(str(request.url),"http://127.0.0.1:11434/api/generate")
            self.assertNotIn("Authorization", request.headers)
            self.assertIn(b'fake-local-model',request.content)
            return httpx.Response(200,json={"response":"A safe draft."})
        self.assertEqual(ollama.draft("Write a greeting","fake-local-model",httpx.MockTransport(handler)),"A safe draft.")
    def test_schema_planning_mode_only(self):
        def handler(request):
            import json
            payload=json.loads(request.content)
            self.assertEqual(payload["format"],{"type":"array","minItems":0,"maxItems":8,"items":{"type":"string","minLength":1,"maxLength":2000}})
            self.assertEqual(payload["options"]["temperature"],0.0)
            return httpx.Response(200,json={"response":'["note: Example"]'})
        self.assertEqual(ollama.draft("Propose a note","local",httpx.MockTransport(handler),planning=True),'["note: Example"]')
    def test_no_sensitive_data(self):
        with self.assertRaises(ValueError): ollama.draft("password test","fake")
