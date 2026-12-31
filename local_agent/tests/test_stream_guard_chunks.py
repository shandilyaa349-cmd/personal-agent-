"""Chunk-preserving credential guard regression for common encoded-prefix overlap."""
import asyncio
import base64
import json
import unittest
from unittest.mock import patch

import httpx
from local_agent.model_boundary import SecretStreamGuard
from local_agent.model_stream import model_stream


class StreamGuardChunkTests(unittest.TestCase):
    def test_coincidental_base64_prefix_preserves_provider_chunks(self):
        # b64('x'*40) begins with eHh4; One ends in a coincidental e.
        guard=SecretStreamGuard("x"*40)
        self.assertEqual(guard.feed("One"),[])
        self.assertEqual(guard.feed(" more"),["One"])
        self.assertEqual(guard.feed(" words."),[" more"," words."])
        self.assertEqual(guard.finish(),[])

    def test_long_safe_chunk_with_short_prefix_released_whole_at_terminal(self):
        guard=SecretStreamGuard("x"*40)
        text="A long ordinary safe reply that ends with a normal e"
        self.assertGreater(len(text),16)
        self.assertEqual(guard.feed(text),[])
        self.assertEqual(guard.finish(),[text])

    def test_encoded_prefix_across_partially_safe_chunks_is_never_released(self):
        key="SyntheticPrivateAzABc_defGhiJkLmNopQrs"
        encoded=base64.b64encode(key.encode()).decode()
        guard=SecretStreamGuard(key)
        self.assertEqual(guard.feed("Ordinary. "),["Ordinary. "])
        # The first held chunk includes harmless text and attacker-controlled suffix.
        self.assertEqual(guard.feed("Unfinished "+encoded[:7]),[])
        self.assertEqual(guard.feed(encoded[7:13]),[])
        with self.assertRaisesRegex(RuntimeError,"credential echo rejected"):
            guard.feed(encoded[13:16])
        # A failed provider stream never invokes finish; no retained chunk escaped.

    def test_mock_protocol_complete_chunks_after_deferred_prefix(self):
        chunks=["One"," more"," words."," A long ordinary response ends here"]
        data="".join("data: "+json.dumps({"choices":[{"delta":{"content":p}}]})+"\n\n" for p in chunks)+"data: [DONE]\n\n"
        async def consume():
            return [v async for v in model_stream("llama.cpp","fixture","Harmless request",
                      transport=httpx.MockTransport(lambda _:httpx.Response(200,content=data)))]
        with patch("local_agent.model_stream.configured_key",return_value="x"*40):
            self.assertEqual(asyncio.run(consume()),chunks)


if __name__=="__main__":
    unittest.main()
