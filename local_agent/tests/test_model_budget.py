import asyncio,json,os,tempfile,threading,time,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import llama,ollama
from local_agent.engine import Engine
from local_agent.model_budget import DEFAULTS,budget_scope,owner_limits
from local_agent.model_stream import model_stream

class ModelBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.key=self.root/'fixture-key';self.key.write_text('x'*40)
        self.payloads=[];self.mode='normal';self.entered=threading.Event()
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.server.peer=self.client_address[0]
                payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.payloads.append(payload)
                outer.entered.set()
                if outer.mode=='slow':
                    time.sleep(2.5)
                body=(b'data: {"choices":[{"delta":{"content":"Budget response"}}]}\n\ndata: [DONE]\n\n'
                      if payload['stream'] else json.dumps({'choices':[{'message':{'content':'Budget response'}}],'usage':{'completion_tokens':3}}).encode())
                try:
                    self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
                except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.daemon_threads=True
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.addCleanup(self.thread.join,0)
        env=patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'fixture-local','PERSONAL_AGENT_LLAMA_API_KEY_FILE':str(self.key),'PERSONAL_AGENT_STREAM_LLAMA_PORT':str(self.server.server_port),'PERSONAL_AGENT_OLLAMA_MODEL':''});env.start();self.addCleanup(env.stop)
        memory=patch('local_agent.resource_report.system_memory',return_value={'available_bytes':3072*1024**2,'source':'test fixture for admission only'});memory.start();self.addCleanup(memory.stop)
        self.app=create_app(self.root/'data');self.client=TestClient(self.app)
        self.headers={'Authorization':'Bearer '+self.app.state.engine.token}
        self.path='/api/resources/model-budget'
        self.limits={'max_output_tokens':32,'max_seconds':1,'max_context_chars':300}
    def save(self):
        response=self.client.put(self.path,headers=self.headers,json={**self.limits,'confirm':True})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()
    def test_confirm_persist_and_actual_sync_stream_requests(self):
        self.limits["max_seconds"]=5
        self.assertEqual(self.client.get(self.path).status_code,401)
        self.assertEqual(self.client.get(self.path,headers=self.headers).json()['limits'],DEFAULTS)
        self.assertEqual(self.client.put(self.path,headers=self.headers,json={**self.limits,'confirm':False}).status_code,400)
        self.assertEqual(self.client.put(self.path,headers=self.headers,json={**self.limits,'max_seconds':100,'confirm':True}).status_code,400)
        result=self.save();self.assertEqual(result['route']['provider'],'llama.cpp');self.assertEqual(result['route']['roles']['stream']['max_output_tokens'],32)
        self.assertEqual(owner_limits(Engine(self.root/'data')),self.limits)
        response=self.client.post('/api/ai/draft',headers=self.headers,json={'text':'Hello'})
        self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['draft'],'Budget response')
        self.assertEqual(self.payloads[-1]['max_tokens'],32);self.assertFalse(self.payloads[-1]['stream'])
        sid=self.client.post('/api/sessions',headers=self.headers,json={'title':'Budget conversation'}).json()['id']
        streamed=self.client.post('/api/sessions/'+sid+'/stream',headers=self.headers,json={'text':'Hello'})
        self.assertIn('Budget response',streamed.text)
        self.assertEqual(self.payloads[-1]['max_tokens'],32);self.assertTrue(self.payloads[-1]['stream'])
        self.assertEqual(self.server.peer,'127.0.0.1')
        self.assertEqual(self.client.get(self.path,headers=self.headers).json()['route']['status'],'responded')
    def test_context_rejection_actual_request_deadline_and_slot_release(self):
        self.save()
        response=self.client.post('/api/ai/draft',headers=self.headers,json={'text':'word '*75})
        self.assertEqual(response.status_code,400);self.assertEqual(self.payloads,[])
        self.mode='slow';start=time.monotonic()
        response=self.client.post('/api/ai/draft',headers=self.headers,json={'text':'Hello'})
        elapsed=time.monotonic()-start
        self.assertEqual(response.status_code,502);self.assertLess(elapsed,2.2)
        self.assertEqual(self.client.get('/api/resources/profile',headers=self.headers).json()['model_active'],0)
        self.mode='normal';self.limits['max_seconds']=5;self.save()
        self.assertEqual(self.client.post('/api/ai/draft',headers=self.headers,json={'text':'Hello'}).status_code,200)
    def test_direct_transport_deadline_and_cancellation(self):
        self.mode='slow'
        with budget_scope(self.limits):
            start=time.monotonic()
            with self.assertRaises(RuntimeError):llama.draft('Hello','fixture-local')
            self.assertLess(time.monotonic()-start,2.2)
        self.entered.clear();cancel=threading.Event()
        def stop():
            self.entered.wait(2);cancel.set()
        thread=threading.Thread(target=stop);thread.start()
        with budget_scope({**self.limits,'max_seconds':5},cancel.is_set):
            start=time.monotonic()
            with self.assertRaisesRegex(RuntimeError,'cancelled'):llama.draft('Hello','fixture-local')
            self.assertLess(time.monotonic()-start,2)
        thread.join(2)
    def test_ollama_request_payload_and_reported_excess_rejected(self):
        def handler(request):
            self.assertEqual(json.loads(request.content)['options']['num_predict'],32)
            return httpx.Response(200,json={'response':'invalid','eval_count':33})
        with budget_scope(self.limits):
            with self.assertRaisesRegex(RuntimeError,'excessive'):ollama.draft('Hello','fixture',httpx.MockTransport(handler))
        async def streaming():
            def stream_handler(request):
                self.assertEqual(json.loads(request.content)['options']['num_predict'],32)
                return httpx.Response(200,content=b'{"response":"done","done":true,"eval_count":33}\n')
            with budget_scope(self.limits):
                with self.assertRaisesRegex(RuntimeError,'excessive'):
                    async for _ in model_stream('ollama','fixture','Hello',httpx.MockTransport(stream_handler)):pass
        asyncio.run(streaming())
if __name__=='__main__':unittest.main()
