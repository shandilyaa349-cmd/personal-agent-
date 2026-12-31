"""Real optional local MiniLM paraphrase search, exact project sources and limits."""
import hashlib,os,shutil,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch,MagicMock
import httpx

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import minilm_embedding as mini

class MiniLMBoundaryTests(unittest.TestCase):
    def test_wrong_embedding_receipt_rejected(self):
        with self.assertRaises(ValueError):mini._vectors({"model":"different","data":[]},1)
        with self.assertRaises(ValueError):mini._vectors({"model":mini.ALIAS,"data":[{"index":0,"embedding":[0.0]*384}]},1)
        with self.assertRaises(ValueError):mini._vectors({"model":mini.ALIAS,"data":[{"index":0,"embedding":[float("nan")]*384}]},1)
    def test_health_response_cap_before_document_data(self):
        proc=MagicMock();proc.poll.return_value=None
        transport=httpx.MockTransport(lambda request:httpx.Response(200,stream=httpx.ByteStream(b"x"*4097)))
        with httpx.Client(transport=transport) as client:
            with self.assertRaisesRegex(RuntimeError,"readiness body exceeded"):
                mini._ready(client,"http://127.0.0.1:1234/health",proc,lambda:None,time.monotonic()+3)

    def test_unconfirmed_process_cleanup_never_claims_exit(self):
        proc=MagicMock();proc.poll.return_value=None
        with self.assertRaisesRegex(RuntimeError,"exit not confirmed"):
            mini._cleanup(proc,None)

    def test_asset_hash_mismatch_rejected_before_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/"model";source.write_bytes(b"wrong")
            with self.assertRaises(ValueError):mini._copy_verified(source,root/"copied",5,"a"*64,lambda:None)
    def test_low_memory_and_wrong_platform_fail_before_spawn(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(mini.subprocess,"Popen") as spawn:
            with patch.object(mini.os,"name","posix"):
                with self.assertRaisesRegex(RuntimeError,"Windows"):mini.similarity(temp,"vehicle",["automobile"],lambda:None)
            with patch.object(mini.os,"name","nt"),patch("local_agent.resource_report.system_memory",return_value={"available_bytes":1}):
                with self.assertRaisesRegex(RuntimeError,"RAM"):mini.similarity(temp,"vehicle",["automobile"],lambda:None)
            spawn.assert_not_called()

@unittest.skipUnless(os.name=="nt" and bool(os.getenv("PERSONAL_AGENT_NATIVE_MINILM_DIR")),"Actual model acceptance requires explicit installed Windows model fixture")
class RealMiniLMProjectTests(unittest.TestCase):
    def test_real_paraphrase_rank_source_readback_and_project_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            parent=Path(temp).resolve();root=parent/"app";cache=parent/"PersonalAgentOS-semantic-model";cache.mkdir()
            original=Path(os.environ["PERSONAL_AGENT_NATIVE_MINILM_DIR"])
            for name in (mini.MODEL_NAME,mini.RUNTIME_NAME):shutil.copyfile(original/name,cache/name)
            app=create_app(root);client=TestClient(app)
            auth={"Authorization":"Bearer "+app.state.engine.token}
            def post(path,body):
                r=client.post(path,json=body,headers=auth);self.assertEqual(r.status_code,200,r.text);return r.json()
            a=post("/api/projects",{"title":"Synthetic semantic A"})["id"]
            b=post("/api/projects",{"title":"Synthetic semantic B"})["id"]
            def index(pid,name,text):
                path="semantic/"+name
                t=post("/api/task",{"text":"workspace create: "+path+"\n"+text})
                if t["status"]=="awaiting_approval":post("/api/tasks/"+t["id"]+"/approve",{})
                selector={"kind":"workspace","path":path}
                p=post("/api/projects/"+pid+"/documents/preview",selector)
                return post("/api/projects/"+pid+"/documents/index",{**selector,"expected_digest":p["source"]["digest"],"approval_id":p["approval_id"],"confirm":True})["document"]
            match="The dealership sells inexpensive used automobiles."
            d=index(a,"vehicle.txt",match)
            index(a,"fruit.txt","The gardener planted tropical fruit orchards.")
            index(a,"food.txt","A recipe for chocolate cake and frosting.")
            index(b,"private.txt","Affordable vehicle automobile sale. Synthetic second project only.")
            query="affordable vehicle"
            lexical=post("/api/projects/"+a+"/retrieve",{"query":query,"method":"lexical"})
            self.assertEqual(lexical["matches"],[])
            with patch.dict(os.environ,{"PERSONAL_AGENT_EMBED_MODEL":""}):
                result=post("/api/projects/"+a+"/retrieve",{"query":query,"method":"semantic"})
            self.assertEqual(result["method"],"local_minilm_embeddings")
            provider=result["provider"]
            self.assertEqual(provider["digest"],mini.MODEL_SHA);self.assertEqual(provider["dimensions"],384)
            self.assertEqual(provider["source_chunks"],3);self.assertTrue(provider["worker_exit_verified"])
            self.assertTrue(provider["offline_inference"])
            hit=result["matches"][0];cite=hit["citation"]
            self.assertEqual(cite["document_id"],d["id"]);self.assertEqual(cite["digest"],hashlib.sha256(match.encode()).hexdigest())
            self.assertEqual(hit["text"],match);self.assertEqual(match[cite["start_offset"]:cite["end_offset"]],hit["text"])
            self.assertGreater(hit["score"],.4)
            self.assertFalse(any("second project" in h["text"] for h in result["matches"]))
            self.assertTrue(result["untrusted_content"]);self.assertFalse(result["executed"])

if __name__=="__main__":unittest.main()
