import asyncio,os,tempfile,unittest,time
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine
from local_agent.model_routes import ModelRoutes
from local_agent.model_budget import budget_scope,usage_scope,effective_budget,reject_excess_tokens
from local_agent.model_stream import model_stream

class RoleBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        key=self.root/"test-key";key.write_text("x"*40)
        env=patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"test-local","PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(key),"PERSONAL_AGENT_OLLAMA_MODEL":""});env.start();self.addCleanup(env.stop)
        mem=patch("local_agent.resource_report.system_memory",return_value={"available_bytes":3*1024**3,"source":"test"});mem.start();self.addCleanup(mem.stop)
        self.app=create_app(self.root/"data");self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.route="/api/resources/model-route/"
        self.task="/api/resources/bounded-draft"
        self.req={"text":"Write a concise note","max_output_tokens":32,"max_seconds":20,"max_context_chars":600,"max_storage_bytes":8192,"paid_ceiling_minor_units":0,"confirm":True}
    def post(self,path,body):return self.c.post(path,headers=self.h,json=body)
    def put(self,path,body):return self.c.put(path,headers=self.h,json=body)
    def test_independent_routes_persist_and_no_remote_or_implicit_fallback(self):
        self.assertEqual(self.c.get("/api/resources/model-budget").status_code,401)
        self.assertEqual(self.put(self.route+"draft",{"provider":"llama.cpp","confirm":False}).status_code,400)
        self.assertEqual(self.put(self.route+"draft",{"provider":"cloud","confirm":True}).status_code,400)
        self.assertEqual(self.put(self.route+"semantic",{"provider":"ollama","confirm":True}).status_code,400)
        self.assertEqual(self.put(self.route+"draft",{"provider":"llama.cpp","confirm":True}).status_code,200)
        self.assertEqual(self.put(self.route+"stream",{"provider":"disabled","confirm":True}).status_code,200)
        with patch.dict(os.environ,{"PERSONAL_AGENT_OLLAMA_MODEL":"local-test"}),patch("local_agent.llama.draft",return_value="local draft") as local:
            routes=ModelRoutes(Engine(self.root/"data"))
            self.assertEqual(routes.choice("draft")[0],"llama.cpp")
            self.assertIsNone(routes.choice("stream"))
            with self.assertRaises(ValueError):routes.choice("planning")
            self.assertEqual(self.post("/api/ai/draft",{"text":"Hello"}).status_code,200)
            sid=self.post("/api/sessions",{"title":"Role route test"}).json()["id"]
            stream=self.post("/api/sessions/"+sid+"/stream",{"text":"Hello"})
            self.assertIn("model_unavailable",stream.text)
            self.assertEqual(local.call_count,1)
        report=self.c.get("/api/resources/model-budget",headers=self.h).json()["role_routes"]
        self.assertEqual(report["draft"]["status"],"responded")
        self.assertEqual(report["planning"]["status"],"not_run")
    def test_storage_cap_zero_paid_budget_and_actual_document_bytes(self):
        def provider(text,model):
            receipt=effective_budget("llama.cpp",prompt=text)
            self.assertEqual(receipt.tokens,32);self.assertEqual(receipt.seconds,20)
            reject_excess_tokens({"usage":{"prompt_tokens":40,"completion_tokens":8,"total_tokens":48}},"llama.cpp",receipt)
            return "A concise local draft."
        with patch("local_agent.llama.draft",side_effect=provider) as mocked:
            bad=self.post(self.task,{**self.req,"paid_ceiling_minor_units":1})
            self.assertEqual(bad.status_code,400);mocked.assert_not_called()
            bad=self.post(self.task,{**self.req,"confirm":False})
            self.assertEqual(bad.status_code,400);mocked.assert_not_called()
            bad=self.post(self.task,{**self.req,"max_storage_bytes":1})
            self.assertEqual(bad.status_code,400);self.assertEqual(list(self.app.state.engine.artifact_root.glob("*.docx")),[])
            r=self.post(self.task,self.req);self.assertEqual(r.status_code,200,r.text)
            result=r.json();self.assertEqual(result["usage"]["total_tokens"],48);self.assertEqual(result["paid_requests"],0)
            data,_,_=self.app.state.engine.artifact_download(result["artifact"]["id"])
            self.assertEqual(len(data),result["artifact_storage_used_bytes"])
            self.assertLessEqual(len(data),8192)
            zero=self.post(self.task,{**self.req,"max_storage_bytes":0}).json()
            self.assertIsNone(zero["artifact"]);self.assertEqual(zero["artifact_storage_used_bytes"],0)
            self.assertEqual(len(list(self.app.state.engine.artifact_root.glob("*.docx"))),1)
    def test_late_output_and_late_artifact_are_withheld(self):
        def late(*args,**kwargs):
            time.sleep(1.2);return "Late output"
        with patch("local_agent.llama.draft",side_effect=late):
            late=self.post(self.task,{**self.req,"max_seconds":1})
            self.assertEqual(late.status_code,409)
            self.assertEqual(list(self.app.state.engine.artifact_root.glob("*.docx")),[])
        from local_agent.bounded_model_task import create_artifact
        def late_create(*args,**kwargs):
            result=create_artifact(*args,**kwargs)
            time.sleep(1.2)
            return result
        with patch("local_agent.llama.draft",return_value="Valid draft"),patch("local_agent.bounded_model_task.create_artifact",side_effect=late_create):
            late=self.post(self.task,{**self.req,"max_seconds":1})
            self.assertEqual(late.status_code,409)
            self.assertEqual(list(self.app.state.engine.artifact_root.glob("*.docx")),[])
            self.assertEqual(self.app.state.engine.list_artifacts()["artifacts"],[])
    def test_nested_budget_never_raises_owner_limit_and_usage_report(self):
        narrow={"max_output_tokens":16,"max_seconds":2,"max_context_chars":300}
        wider={"max_output_tokens":128,"max_seconds":20,"max_context_chars":600}
        with budget_scope(narrow),usage_scope() as usage:
            with budget_scope(wider):
                b=effective_budget("llama.cpp")
                self.assertEqual((b.tokens,b.seconds,b.context_chars),(16,2,300))
                with self.assertRaises(RuntimeError):reject_excess_tokens({"usage":{"prompt_tokens":20,"completion_tokens":6,"total_tokens":99}},"llama.cpp",b)
                reject_excess_tokens({"usage":{"prompt_tokens":20,"completion_tokens":6,"total_tokens":26}},"llama.cpp",b)
            self.assertEqual(usage["total_tokens"],26)
        with usage_scope() as missing:self.assertEqual(missing["source"],"not_reported")
    def test_stream_requests_usage_and_records_count_not_estimate(self):
        async def run():
            def handler(request):
                import json
                self.assertTrue(json.loads(request.content)["stream_options"]["include_usage"])
                return httpx.Response(200,content=b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":2,"total_tokens":11}}\n\ndata: [DONE]\n\n')
            with usage_scope() as usage:
                result=[part async for part in model_stream("llama.cpp","test-local","Hello",httpx.MockTransport(handler))]
                self.assertEqual(result,["Hello"]);self.assertEqual(usage["total_tokens"],11)
        asyncio.run(run())
if __name__=="__main__":unittest.main()
