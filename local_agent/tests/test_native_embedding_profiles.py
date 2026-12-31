import hashlib,os,shutil,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from fastapi.testclient import TestClient
from local_agent import local_embedding,minilm_embedding as mini
from local_agent.model_routes import ModelRoutes,ROLES
from local_agent.app import create_app

ENV={"PERSONAL_AGENT_EMBED_MODEL":"","PERSONAL_AGENT_NATIVE_EMBED_PROFILE":""}

class NativeProfilesTests(unittest.TestCase):
    def test_manifest_and_default_unchanged(self):
        with patch.dict(os.environ,ENV):
            self.assertIs(mini.configured_profile(),mini.MINILM)
            self.assertEqual(mini.MINILM.digest,mini.MODEL_SHA)
            self.assertEqual(mini.MINILM.dimensions,384)
        self.assertEqual(mini.QWEN3.size,639150592)
        self.assertEqual(mini.QWEN3.digest,"06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439")
        self.assertIn("/resolve/d20cf9c16f82914a21dbd9c645f56895fb1d7750/",mini.QWEN3.url)
        self.assertEqual(mini.QWEN3.pooling,"last")
        self.assertGreater(mini.QWEN3.min_ram,mini.QWEN3.memory_cap)

    def test_explicit_profile_no_fallback_or_conflicting_provider(self):
        with patch.dict(os.environ,{**ENV,"PERSONAL_AGENT_NATIVE_EMBED_PROFILE":mini.QWEN3.name}):
            with patch.object(mini,"similarity",side_effect=RuntimeError("Synthetic asset missing")) as native:
                with self.assertRaisesRegex(RuntimeError,"asset missing"):
                    local_embedding.similarity("cars",["vehicles"],lambda:None,minilm_root=Path("fixture"))
                native.assert_called_once()
                self.assertIs(native.call_args.kwargs["profile"],mini.QWEN3)
            with patch.dict(os.environ,{"PERSONAL_AGENT_EMBED_MODEL":"qwen3-embedding"}):
                with self.assertRaisesRegex(RuntimeError,"Choose either"):
                    local_embedding.configured_model()
        with patch.dict(os.environ,{**ENV,"PERSONAL_AGENT_NATIVE_EMBED_PROFILE":"https://bad.invalid"}):
            with self.assertRaisesRegex(RuntimeError,"Unknown fixed"):
                mini.configured_profile()

    def test_exact_vector_identity_and_dimension_no_cross_profile(self):
        def packet(alias,dimension):
            return {"model":alias,"data":[{"index":0,"embedding":[1.0]+[0.0]*(dimension-1)}]}
        self.assertEqual(len(mini._vectors(packet(mini.QWEN3.alias,1024),1,mini.QWEN3)[0]),1024)
        for bad in (packet(mini.MINILM.alias,1024),packet(mini.QWEN3.alias,384)):
            with self.assertRaises(ValueError):mini._vectors(bad,1,mini.QWEN3)
        with self.assertRaises(ValueError):mini._vectors(packet(mini.QWEN3.alias,1024),1,mini.MINILM)

    def test_query_instruction_separate_docs_and_context_guard(self):
        q="Navi Mumbai mein internship"
        docs=["Mumbai finance internship.","Synthetic orchard fruit."]
        self.assertEqual(mini._input_batches(mini.MINILM,q,docs),[[q,*docs]])
        qwen=mini._input_batches(mini.QWEN3,q,docs)
        self.assertEqual(qwen[0],[mini.QWEN3.query_instruction+q])
        self.assertIn("\nQuery: ",qwen[0][0])
        self.assertEqual(qwen[1:],[[d] for d in docs])
        with self.assertRaisesRegex(ValueError,"bounded context"):
            mini._input_batches(mini.QWEN3,q,["\u0915"*600])
        with patch.object(mini.os,"name","nt"),patch("local_agent.resource_report.system_memory",return_value={"available_bytes":mini.QWEN3.min_ram-1}),patch.object(mini.subprocess,"Popen") as spawn:
            with self.assertRaisesRegex(RuntimeError,"RAM guard"):
                mini.similarity("does-not-exist",q,docs,lambda:None,profile=mini.QWEN3)
            spawn.assert_not_called()

    def test_route_never_reuses_minilm_receipt_for_qwen(self):
        class Assets:
            def __truediv__(self,name):return self
            def is_file(self):return True
            def stat(self):return SimpleNamespace(st_size=self.size)
        # Mock only file-presence stat; no model quality or real inference assertion.
        class Cache:
            def __truediv__(self,name):
                if name=="PersonalAgentOS-semantic-model":return self
                asset=Assets()
                asset.size={mini.MODEL_NAME:mini.MODEL_BYTES,mini.QWEN3.filename:mini.QWEN3.size,mini.RUNTIME_NAME:mini.RUNTIME_BYTES}[name]
                return asset
        routes=ModelRoutes(SimpleNamespace(root=SimpleNamespace(parent=Cache())))
        routes.record_semantic({"provider":mini.MINILM.provider,"digest":mini.MINILM.digest,"dimensions":384,"worker_exit_verified":True})
        with patch.object(routes,"preferences",return_value=dict.fromkeys(ROLES,"disabled")),patch.object(routes,"choice",return_value=None),patch.object(os,"name","nt"):
            with patch.dict(os.environ,ENV):
                self.assertEqual(routes.report({})["semantic"]["status"],"responded")
            with patch.dict(os.environ,{**ENV,"PERSONAL_AGENT_NATIVE_EMBED_PROFILE":mini.QWEN3.name}):
                route=routes.report({})["semantic"]
                self.assertEqual(route["status"],"assets_present_not_checked")
                self.assertEqual(route["dimensions"],1024)
                self.assertNotIn("last_receipt",route)
                routes.record_semantic({"provider":mini.QWEN3.provider,"digest":mini.QWEN3.digest,"dimensions":384,"worker_exit_verified":True})
                self.assertEqual(routes.report({})["semantic"]["status"],"assets_present_not_checked")
                routes.record_semantic({"provider":mini.QWEN3.provider,"digest":mini.QWEN3.digest,"dimensions":1024,"worker_exit_verified":True})
                self.assertEqual(routes.report({})["semantic"]["status"],"responded")

    def test_real_index_switch_preserves_source_and_scope_protocol_fixture(self):
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,ENV):
            app=create_app(Path(temp).resolve())
            client=TestClient(app)
            headers={"Authorization":"Bearer "+app.state.engine.token}
            def post(path,body):
                r=client.post(path,headers=headers,json=body)
                self.assertEqual(r.status_code,200,r.text)
                return r.json()
            a=post("/api/projects",{"title":"Synthetic project"})["id"]
            b=post("/api/projects",{"title":"Other project"})["id"]
            def index(pid,name,value):
                path="semantic/"+name
                t=post("/api/task",{"text":"workspace create: "+path+"\n"+value})
                if t["status"]=="awaiting_approval":post("/api/tasks/"+t["id"]+"/approve",{})
                selector={"kind":"workspace","path":path}
                review=post("/api/projects/"+pid+"/documents/preview",selector)
                return post("/api/projects/"+pid+"/documents/index",{**selector,"expected_digest":review["source"]["digest"],"approval_id":review["approval_id"],"confirm":True})["document"]
            doc=index(a,"orchard.txt","Synthetic orchard banana delivery.")
            index(b,"private.txt","Unrelated confidential project text.")
            calls=[]
            def fixture(root,query,texts,check,*,profile):
                calls.append((profile.name,query,tuple(texts)))
                check()
                return [0.9],{"provider":profile.provider,"profile":profile.name,"model":profile.receipt_model,"digest":profile.digest,"dimensions":profile.dimensions,"source_chunks":len(texts),"worker_exit_verified":True}
            # Only inference boundary is a synthetic test adapter. Actual project
            # index, stored citation, query route, source readback and scope are exercised.
            with patch.object(mini,"similarity",side_effect=fixture):
                before=post("/api/projects/"+a+"/retrieve",{"query":"orchard","method":"semantic"})
                with patch.dict(os.environ,{"PERSONAL_AGENT_NATIVE_EMBED_PROFILE":mini.QWEN3.name}):
                    after=post("/api/projects/"+a+"/retrieve",{"query":"orchard","method":"semantic"})
                self.assertEqual(before["method"],"local_minilm_embeddings")
                self.assertEqual(after["method"],"local_qwen3_embeddings")
                self.assertEqual(after["provider"]["dimensions"],1024)
                self.assertEqual(after["matches"][0]["citation"],before["matches"][0]["citation"])
                self.assertEqual(after["matches"][0]["citation"]["document_id"],doc["id"])
                self.assertEqual(after["matches"][0]["citation"]["digest"],hashlib.sha256(b"Synthetic orchard banana delivery.").hexdigest())
                self.assertEqual(calls,[("minilm","orchard",("Synthetic orchard banana delivery.",)),(mini.QWEN3.name,"orchard",("Synthetic orchard banana delivery.",))])

@unittest.skipUnless(os.name=="nt" and bool(os.getenv("PERSONAL_AGENT_NATIVE_QWEN3_DIR")),
                     "Actual Qwen embedding requires explicit installed Windows model fixture")
class RealQwen3ProfileTests(unittest.TestCase):
    def test_local_cross_lingual_rank_and_worker_exit(self):
        from local_agent.resource_report import system_memory
        if system_memory().get("available_bytes",0)<mini.QWEN3.min_ram:
            self.skipTest("Physical RAM below Qwen worker guard")
        with tempfile.TemporaryDirectory() as temp:
            parent=Path(temp).resolve()
            cache=parent/"PersonalAgentOS-semantic-model";cache.mkdir()
            original=Path(os.environ["PERSONAL_AGENT_NATIVE_QWEN3_DIR"]).resolve()
            for name in (mini.QWEN3.filename,mini.RUNTIME_NAME):
                shutil.copyfile(original/name,cache/name)
            query="Mumbai mein finance internship chahiye"
            docs=["A finance internship is available in Mumbai.","Banana trees are grown in tropical orchards.","Chocolate cake recipe with frosting."]
            with patch.dict(os.environ,{**ENV,"PERSONAL_AGENT_NATIVE_EMBED_PROFILE":mini.QWEN3.name}):
                scores,receipt=local_embedding.similarity(query,docs,lambda:None,minilm_root=cache)
            self.assertEqual(receipt["provider"],mini.QWEN3.provider)
            self.assertEqual(receipt["digest"],mini.QWEN3.digest)
            self.assertEqual(receipt["dimensions"],1024)
            self.assertTrue(receipt["worker_exit_verified"])
            self.assertTrue(receipt["offline_inference"])
            self.assertEqual(max(range(len(scores)),key=scores.__getitem__),0)

if __name__=="__main__":unittest.main()
